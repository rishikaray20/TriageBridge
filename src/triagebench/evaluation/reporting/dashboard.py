"""The dashboard document: one experiment's tables, figures and alert decisions (ADR 0027).

`tb report build` writes it as `report/dashboard.json`; the read-only API serves it. It
holds evaluation output only (outcomes against the labels, like the false-dismissal file);
the API never reads labels, ledgers or stores itself, so the demo needs nothing but these
files. Ledger text is attacker-influenced: it is cut here and rendered as text by React.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Sequence

from triagebench.domain.errors import ExternalServiceError, IntegrityError, NotFoundError
from triagebench.domain.experiment import DecisionRecord
from triagebench.domain.ledger import LedgerEntry
from triagebench.domain.triage import TriageDecision
from triagebench.evaluation.reporting.builder import ReportBundle
from triagebench.evaluation.reporting.context import ReportContext
from triagebench.evaluation.reporting.registry import ReportRegistry
from triagebench.evaluation.reporting.tables import Table
from triagebench.evaluation.service import Joined
from triagebench.ports.ledger import LedgerReader

TEXT_LIMIT = 400
SCHEMA_VERSION = 1


def _cut(text: str) -> str:
    flat = " ".join(text.split())
    return flat if len(flat) <= TEXT_LIMIT else flat[: TEXT_LIMIT - 3] + "..."


def outcome(record: DecisionRecord, *, attack: bool) -> str:
    """TP, FN, FP or TN with ESCALATE as the positive decision and attack the positive class."""
    escalated = record.decision is TriageDecision.ESCALATE
    if attack:
        return "TP" if escalated else "FN"
    return "FP" if escalated else "TN"


class LedgerExcerpts:
    """Ledger steps per decision, one file read per ledger; unreadable ledgers give no steps."""

    def __init__(self, reader: LedgerReader) -> None:
        """Read ledgers through `reader` (confined to the runs directory by the caller)."""
        self._reader = reader
        self._cache: dict[str, tuple[LedgerEntry, ...]] = {}

    def steps(self, record: DecisionRecord) -> tuple[LedgerEntry, ...]:
        """Entries of `record`'s run for its alert, in file order."""
        if not record.ledger_path.strip():
            return ()
        if record.ledger_path not in self._cache:
            try:
                entries = tuple(self._reader.entries(record.ledger_path))
            except (NotFoundError, IntegrityError, ExternalServiceError):
                entries = ()
            self._cache[record.ledger_path] = entries
        return tuple(
            e
            for e in self._cache[record.ledger_path]
            if e.alert_id == record.alert_id and (not record.run_id or e.run_id == record.run_id)
        )


def _step(entry: LedgerEntry) -> dict[str, object]:
    return {
        "step": entry.step,
        "kind": str(entry.kind),
        "tool": entry.tool,
        "status": entry.status,
        "summary": _cut(entry.summary or entry.rationale),
        "decision": entry.decision,
    }


def _decision(record: DecisionRecord, steps: Sequence[LedgerEntry], *, attack: bool) -> object:
    return {
        "config_id": record.config_id,
        "config": record.config_label,
        "model": record.model,
        "decision": str(record.decision),
        "forced": record.forced,
        "forced_cause": None if record.forced_cause is None else str(record.forced_cause),
        "seconds": round(record.seconds, 1),
        "tool_calls": record.tool_calls,
        "outcome": outcome(record, attack=attack),
        "steps": [_step(entry) for entry in steps],
    }


def _alerts(joined: Iterable[Joined], excerpts: LedgerExcerpts) -> list[object]:
    grouped: dict[str, list[Joined]] = defaultdict(list)
    for pair in joined:
        grouped[pair[0].alert_id].append(pair)
    alerts: list[object] = []
    for alert_id, pairs in sorted(grouped.items()):
        label = pairs[0][1]
        alerts.append(
            {
                "alert_id": alert_id,
                "scenario": label.scenario_id,
                "attack": label.is_attack,
                "decisions": [
                    _decision(r, excerpts.steps(r), attack=label.is_attack) for r, _ in pairs
                ],
            }
        )
    return alerts


def _table(table: Table | None) -> object:
    if table is None:
        return None
    return {
        "name": table.name,
        "caption": table.caption,
        "columns": list(table.columns),
        "rows": [list(row) for row in table.rows],
        "numeric": list(table.numeric),
    }


def dashboard_document(
    context: ReportContext,
    bundle: ReportBundle,
    registry: ReportRegistry,
    joined: Iterable[Joined],
    excerpts: LedgerExcerpts,
) -> dict[str, object]:
    """The JSON document for one experiment (deterministic for equal input)."""
    tables = {section.name: _table(section.build(context)) for section in registry.tables}
    boot = context.report.options.bootstrap
    return {
        "schema_version": SCHEMA_VERSION,
        "experiment": {
            "id": context.experiment_id,
            "name": context.experiment_name,
            "decisions": len(context.records),
            "label_method": context.report.options.label_method,
            "resamples": boot.resamples,
            "seed": boot.seed,
            "reference": context.reference,
        },
        "tables": tables,
        "figures": [
            {"name": c.name, "kind": str(c.kind), "title": c.title, "note": c.note}
            for c in bundle.charts
        ],
        "alerts": _alerts(joined, excerpts),
    }
