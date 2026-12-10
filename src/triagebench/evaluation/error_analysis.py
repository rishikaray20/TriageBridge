"""Error analysis: every false dismissal with its ledger excerpt, gate result and misread step.

A *false dismissal* is an attack alert whose decision is DISMISS. For each one this module
reads the alert's entries from the ledger the record points to (through the `LedgerReader`
port) and reports:

- the ledger excerpt: every entry of the record's run for that alert, in order;
- the gate result: the last GATE entry (round, passed or unmet requirements), or that no
  gate was evaluated;
- the **misread tool result**, defined operationally (`docs/metrics.md`):
  1. the first cited step (evidence or benign evidence, lowest step number) whose status is
     `empty_no_coverage`, `error` or `unsupported`: the agent leaned on a result that is not
     evidence;
  2. otherwise the first step cited as benign evidence: the result the agent read as
     proof that the activity is benign;
  3. otherwise the first tool step: the agent dismissed without citing anything, so the
     first result it saw is reported;
  4. otherwise none (no tool step was recorded).

  Only TOOL_CALL entries that ran (status not `skipped`) count, and only those of the same
  self-consistency sample as the DECISION entry when the ledger tags samples.

The Markdown is returned as text; `TextFileWriter` stores it.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

from triagebench.domain.errors import ExternalServiceError, IntegrityError, NotFoundError
from triagebench.domain.experiment import DecisionRecord
from triagebench.domain.ground_truth import GroundTruthLabel
from triagebench.domain.ledger import EntryKind, LedgerEntry
from triagebench.domain.query import QueryStatus
from triagebench.domain.triage import TriageDecision
from triagebench.evaluation.escape import markdown_code, markdown_text
from triagebench.evaluation.metrics import SYSTEM_FORCED_CAUSES
from triagebench.ports.ledger import LedgerReader

NOT_EVIDENCE = frozenset(
    {str(QueryStatus.EMPTY_NO_COVERAGE), str(QueryStatus.ERROR), str(QueryStatus.UNSUPPORTED)}
)
SKIPPED = "skipped"
RULE_NOT_EVIDENCE = "cited step that is not evidence (empty without coverage, error, unsupported)"
RULE_BENIGN = "first step cited as benign evidence"
RULE_FIRST_TOOL = "first tool step (nothing usable was cited)"
RULE_NONE = "no tool step recorded"
_SUMMARY_LIMIT = 200


@dataclass(frozen=True, slots=True)
class Misread:
    """The tool result the agent misread, and which rule of the definition selected it."""

    rule: str
    entry: LedgerEntry | None = None


@dataclass(frozen=True, slots=True)
class FalseDismissal:
    """One false dismissal with its evidence trail."""

    record: DecisionRecord
    attack_step: str | None
    excerpt: tuple[LedgerEntry, ...]
    gate: str
    misread: Misread
    ledger_problem: str = ""


def _int_list(value: object) -> list[int]:
    if not isinstance(value, list | tuple):
        return []
    return [item for item in value if isinstance(item, int) and not isinstance(item, bool)]


def _last(entries: Sequence[LedgerEntry], kind: EntryKind) -> LedgerEntry | None:
    matching = [entry for entry in entries if entry.kind is kind]
    return matching[-1] if matching else None


def describe_gate(excerpt: Sequence[LedgerEntry], record: DecisionRecord) -> str:
    """The last gate evaluation in words."""
    gates = [entry for entry in excerpt if entry.kind is EntryKind.GATE]
    if not gates:
        return f"no gate evaluated (record gate_triggered={record.gate_triggered})"
    last = gates[-1].data
    raw = last.get("unmet")
    unmet = [str(item) for item in raw] if isinstance(raw, list | tuple) else []
    verdict = "passed" if last.get("passed") else f"unmet: {', '.join(unmet) or '?'}"
    return f"{len(gates)} evaluation(s); last (round {last.get('round', '?')}): {verdict}"


def find_misread(excerpt: Sequence[LedgerEntry]) -> Misread:
    """Apply the operational definition of the misread tool result (module docstring)."""
    decision = _last(excerpt, EntryKind.DECISION)
    data: Mapping[str, object] = decision.data if decision else {}
    tools = _tool_steps(excerpt, data.get("sample"))
    by_number: dict[int, LedgerEntry] = {}
    for entry in tools:
        by_number.setdefault(entry.step, entry)
    benign = sorted(set(_int_list(data.get("benign_evidence_steps"))))
    cited = sorted(set(_int_list(data.get("evidence_steps"))) | set(benign))
    for number in cited:
        cited_entry = by_number.get(number)
        if cited_entry is not None and cited_entry.status in NOT_EVIDENCE:
            return Misread(RULE_NOT_EVIDENCE, cited_entry)
    for number in benign:
        if number in by_number:
            return Misread(RULE_BENIGN, by_number[number])
    if tools:
        return Misread(RULE_FIRST_TOOL, min(tools, key=lambda entry: entry.step))
    return Misread(RULE_NONE)


def _tool_steps(excerpt: Sequence[LedgerEntry], sample: object) -> list[LedgerEntry]:
    ran = [e for e in excerpt if e.kind is EntryKind.TOOL_CALL and e.status != SKIPPED]
    same = [e for e in ran if e.data.get("sample") == sample]
    return same or ran


class FalseDismissalAnalyzer:
    """Collects false dismissals and their evidence trails through a `LedgerReader`."""

    def __init__(self, reader: LedgerReader) -> None:
        """Read ledgers with `reader`."""
        self._reader = reader
        self._cache: dict[str, tuple[tuple[LedgerEntry, ...], str]] = {}

    def analyse(
        self, joined: Iterable[tuple[DecisionRecord, GroundTruthLabel]]
    ) -> tuple[FalseDismissal, ...]:
        """Every false dismissal among `(record, label)` pairs, in record key order."""
        out: list[FalseDismissal] = []
        for record, label in sorted(joined, key=lambda pair: pair[0].key):
            if label.is_attack and record.decision is TriageDecision.DISMISS:
                out.append(self._one(record, label))
        return tuple(out)

    def _one(self, record: DecisionRecord, label: GroundTruthLabel) -> FalseDismissal:
        entries, problem = self._entries(record.ledger_path)
        excerpt = tuple(
            entry
            for entry in entries
            if entry.alert_id == record.alert_id
            and (not record.run_id or entry.run_id == record.run_id)
        )
        if not problem and not excerpt:
            problem = "the ledger has no entries for this alert and run"
        return FalseDismissal(
            record=record,
            attack_step=label.attack_step,
            excerpt=excerpt,
            gate=describe_gate(excerpt, record),
            misread=find_misread(excerpt),
            ledger_problem=problem,
        )

    def _entries(self, location: str) -> tuple[tuple[LedgerEntry, ...], str]:
        if not location.strip():
            return (), "the record has no ledger path"
        if location not in self._cache:
            try:
                self._cache[location] = (tuple(self._reader.entries(location)), "")
            except (NotFoundError, IntegrityError, ExternalServiceError) as error:
                self._cache[location] = ((), f"ledger unreadable: {error}")
        return self._cache[location]


def _cell(text: str) -> str:
    """Untrusted text, cut to the summary limit, then escaped (ADR 0025)."""
    flat = " ".join(text.split())
    cut = flat if len(flat) <= _SUMMARY_LIMIT else flat[: _SUMMARY_LIMIT - 3] + "..."
    return markdown_text(cut)


def _code_cell(text: str) -> str:
    return markdown_code(text, in_table=True) if text else ""


def _excerpt_table(excerpt: Sequence[LedgerEntry]) -> list[str]:
    lines = ["| step | kind | tool | status | decision | summary |", "|---|---|---|---|---|---|"]
    lines.extend(
        f"| {e.step} | {e.kind} | {_code_cell(e.tool)} | {_code_cell(e.status)} "
        f"| {_cell(e.decision)} "
        f"| {_cell(e.summary or e.rationale)} |"
        for e in excerpt
    )
    return lines


def _misread_lines(misread: Misread) -> list[str]:
    entry = misread.entry
    if entry is None:
        return [f"- misread tool result: none ({misread.rule})"]
    arguments = json.dumps(dict(entry.arguments), sort_keys=True, default=str)
    return [
        (
            f"- misread tool result ({misread.rule}): step {entry.step} "
            f"{markdown_code(entry.tool)} status {markdown_code(entry.status)}"
        ),
        f"  - arguments: {markdown_code(arguments)}",
        f"  - result: {_cell(entry.summary)}",
    ]


def _item_lines(number: int, item: FalseDismissal) -> list[str]:
    record = item.record
    decision = _last(item.excerpt, EntryKind.DECISION)
    lines = [
        f"## {number}. {markdown_code(record.alert_id)} ({_cell(record.scenario_id)})",
        "",
        (
            f"- configuration: {_cell(record.config_label)} "
            f"({markdown_code(record.config_id)}), "
            f"model {_cell(record.model)}, attempt {record.attempt}"
        ),
        f"- attack step (label): {_cell(item.attack_step or 'n/a')}",
        (
            f"- ledger: {markdown_code(record.ledger_path or 'n/a')}, "
            f"run {markdown_code(record.run_id or 'n/a')}"
        ),
        f"- gate: {_cell(item.gate)}",
        *_misread_lines(item.misread),
        f"- rationale: {_cell(decision.rationale) if decision else 'n/a'}",
    ]
    if item.ledger_problem:
        lines.append(f"- ledger problem: {_cell(item.ledger_problem)}")
    if item.excerpt:
        lines.extend(["", *_excerpt_table(item.excerpt)])
    return [*lines, ""]


def masked_attacks(
    joined: Iterable[tuple[DecisionRecord, GroundTruthLabel]],
) -> tuple[DecisionRecord, ...]:
    """Attack alerts escalated only because a system failure forced it (issue 1).

    The strategy never decided these: the budget, the model server, the parser or an
    internal error forced ESCALATE. Whether it would have dismissed them is unknown, so
    they are listed instead of silently counting as caught attacks.
    """
    return tuple(
        record
        for record, label in sorted(joined, key=lambda pair: pair[0].key)
        if label.is_attack and record.forced_cause in SYSTEM_FORCED_CAUSES
    )


def _masked_lines(masked: Sequence[DecisionRecord]) -> list[str]:
    if not masked:
        return []
    lines = [
        "## Forced decisions on attacks",
        "",
        (
            f"{len(masked)} attack alert(s) were escalated only because a budget, server, "
            "parse or internal failure forced it. They are not caught attacks: the "
            "strategy did not decide them (metrics.json, `excluding_system_forced`)."
        ),
        "",
        "| alert | config | model | forced cause | seconds |",
        "|---|---|---|---|---:|",
    ]
    lines.extend(
        f"| {_cell(r.alert_id)} | {_cell(r.config_label)} | {_cell(r.model)} | "
        f"{r.forced_cause} | {r.seconds:.0f} |"
        for r in masked
    )
    return [*lines, ""]


def render_false_dismissals(
    title: str, items: Sequence[FalseDismissal], masked: Sequence[DecisionRecord] = ()
) -> str:
    """Markdown report of `items` and forced attack escalations (deterministic)."""
    lines = [
        f"# False dismissals: {title}",
        "",
        (
            f"{len(items)} attack alert(s) dismissed. The misread tool result is the first "
            "cited step that is not evidence, else the first benign-evidence step, else the "
            "first tool step (docs/metrics.md, error analysis)."
        ),
        "",
    ]
    for number, item in enumerate(items, start=1):
        lines.extend(_item_lines(number, item))
    lines.extend(_masked_lines(masked))
    return "\n".join(lines).rstrip("\n") + "\n"
