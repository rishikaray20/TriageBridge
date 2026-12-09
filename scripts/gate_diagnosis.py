"""Gate diagnosis (final build, Step 3): why did `evidence_sufficient` escalate benign alerts?

Dev split only. Reads the results store (decisions, ledger pointers), the ledgers and the
dev labels (to pick the benign alerts; a diagnosis, never an input to any agent). Prints a
Markdown table, one row per benign alert escalated by an `evidence_sufficient*` config:
the unmet gate requirements of the first gate round with a root cause for each, and what
ended the investigation (the model chose ESCALATE, or the gate forced it).

It then prints, for every dev-sample alert (no labels), whether the coverage requirement
can be met at all from the telemetry, for three windows: 24 h back to the alert, the alert
+/- 1 h (the window the gate message names) and +/- 30 min.

Usage: uv run python scripts/gate_diagnosis.py
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from datetime import timedelta

from triagebench.adapters.config.checklists import load_checklist
from triagebench.bootstrap.container import Container
from triagebench.bootstrap.settings import Settings
from triagebench.domain.alert import Alert
from triagebench.domain.experiment import AlertSet, DecisionRecord, latest_attempts
from triagebench.domain.ledger import EntryKind, LedgerEntry
from triagebench.domain.telemetry import EventDataset
from triagebench.domain.time import TimeWindow
from triagebench.domain.triage import TriageDecision

GATED = ("evidence_sufficient", "evidence_sufficient_challenger")
ARGUMENT_ERROR = "invalid arguments"


def _tool_steps(entries: Sequence[LedgerEntry]) -> list[LedgerEntry]:
    return [e for e in entries if e.kind is EntryKind.TOOL_CALL and e.status != "skipped"]


def _first_gate(entries: Sequence[LedgerEntry]) -> LedgerEntry | None:
    return next((e for e in entries if e.kind is EntryKind.GATE), None)


def _coverage_cause(steps: Sequence[LedgerEntry], gate: LedgerEntry) -> str:
    calls = [s for s in steps if s.tool == "check_coverage" and s.step <= _gate_step(gate)]
    if not calls:
        return "no check_coverage call"
    wanted = {str(x) for x in _list(gate.data.get("required_sources"))}
    for call in calls:
        verified = {str(x) for x in _list(call.data.get("coverage_verified"))}
        if wanted and wanted <= verified:
            return "window ends at the alert time (half-open window)"
    return "required sources not complete (quiet hours counted as gaps)"


def _gate_step(gate: LedgerEntry) -> int:
    return gate.step if gate.step else 10**6


def _checklist_cause(steps: Sequence[LedgerEntry], gate: LedgerEntry) -> str:
    errors = [s for s in steps if s.status == "error" and s.step <= _gate_step(gate)]
    if any(ARGUMENT_ERROR in str(s.data.get("detail", "")) for s in errors):
        return "tool argument errors"
    return "required check not run"


def _list(value: object) -> list[object]:
    return list(value) if isinstance(value, list | tuple) else []


def _causes(entries: Sequence[LedgerEntry], gate: LedgerEntry) -> list[str]:
    steps = _tool_steps(entries)
    out: list[str] = []
    for requirement in (str(u) for u in _list(gate.data.get("unmet"))):
        cause = {
            "coverage_verified": lambda: _coverage_cause(steps, gate),
            "checklist_satisfied": lambda: _checklist_cause(steps, gate),
            "positive_benign_evidence": lambda: "no positive HIT cited",
            "empty_results_covered": lambda: "cited an error or no-coverage step",
        }.get(requirement, lambda: "unknown")()
        out.append(f"{requirement}: {cause}")
    return out


def _ending(record: DecisionRecord, gates: int) -> str:
    if record.forced:
        return f"forced ({record.forced_cause})"
    if gates == 0:
        return "model chose ESCALATE (gate never ran)"
    return "model chose ESCALATE after the gate feedback"


def _row(container: Container, record: DecisionRecord) -> tuple[str, list[str], str]:
    entries = [
        e
        for e in container.ledger_reader().entries(record.ledger_path)
        if e.alert_id == record.alert_id and e.run_id == record.run_id
    ]
    gates = [e for e in entries if e.kind is EntryKind.GATE]
    gate = _first_gate(entries)
    causes = _causes(entries, gate) if gate else ["(no gate round)"]
    return record.alert_id, causes, _ending(record, len(gates))


def _benign_escalations(container: Container, experiment_id: str) -> list[DecisionRecord]:
    records = [
        r
        for r in latest_attempts(container.results_store().records(experiment_id))
        if r.strategy in GATED and r.decision is TriageDecision.ESCALATE and not r.retryable
    ]
    method = container.settings.labels.methods[0]
    joined = container.evaluation_service().join(records, method)
    return [record for record, label in joined if not label.is_attack]


WINDOWS = {
    "24h back": (timedelta(hours=24), timedelta(0)),
    "+/- 1 h": (timedelta(hours=1), timedelta(hours=1)),
    "+/- 30 min": (timedelta(minutes=30), timedelta(minutes=30)),
}


def _satisfiable(container: Container, alert: Alert, sources: tuple[EventDataset, ...]) -> str:
    marks = []
    for before, after in WINDOWS.values():
        window = TimeWindow(alert.timestamp - before, alert.timestamp + after)
        wanted = sources or tuple(EventDataset)
        report = container.coverage_inspector.inspect(
            alert.scenario_id, window, wanted, alert.host.name
        )
        entries = report.entries
        ok = all(e.is_complete for e in entries) if sources else any(e.is_complete for e in entries)
        marks.append("yes" if ok else "no")
    return " | ".join(marks)


def feasibility(container: Container) -> None:
    """Coverage feasibility per required-source group over the dev sample (no labels)."""
    checklist = load_checklist(container.settings.paths.checklists_config)
    tally: Counter[tuple[str, str]] = Counter()
    for scenario_id, alert_id in container.alert_sets().alert_ids(AlertSet.DEV_SAMPLE):
        alert = container.alert_store.get_alert(scenario_id, alert_id)
        sources = checklist.requirements_for(alert.rule_groups).sources
        group = ", ".join(str(s) for s in sources) or "(any source)"
        tally[(group, _satisfiable(container, alert, sources))] += 1
    print()
    print(f"| required sources | alerts | {' | '.join(WINDOWS)} |")
    print("|---|---:|" + "---|" * len(WINDOWS))
    for (group, marks), count in sorted(tally.items()):
        print(f"| {group} | {count} | {marks} |")


def main() -> None:
    """Print the diagnosis table, a tally of root causes and the feasibility table."""
    with Container(Settings()) as container:
        tally: Counter[str] = Counter()
        print("| experiment | model | alert | first-round unmet requirement: cause | ending |")
        print("|---|---|---|---|---|")
        for experiment_id in container.results_store().experiments():
            for record in _benign_escalations(container, experiment_id):
                alert_id, causes, ending = _row(container, record)
                tally.update(causes)
                tally[ending] += 1
                cells = "<br>".join(causes)
                print(f"| {experiment_id} | {record.model} | {alert_id} | {cells} | {ending} |")
        print()
        for cause, count in tally.most_common():
            print(f"- {count} x {cause}")
        feasibility(container)


if __name__ == "__main__":
    main()
