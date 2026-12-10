from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path

import pytest

from tests.builders import T0, label
from tests.fakes_evaluation import record
from tests.fakes_ledger import InMemoryLedgerStore
from triagebench.adapters.ledger.jsonl import JsonlLedgerReader
from triagebench.domain.ledger import EntryKind, LedgerEntry
from triagebench.domain.triage import ForcedCause
from triagebench.evaluation.error_analysis import (
    RULE_BENIGN,
    RULE_FIRST_TOOL,
    RULE_NONE,
    RULE_NOT_EVIDENCE,
    FalseDismissalAnalyzer,
    find_misread,
    masked_attacks,
    render_false_dismissals,
)

pytestmark = pytest.mark.unit


def _entry(  # noqa: PLR0913 - mirrors the ledger fields a test sets
    alert_id: str,
    kind: EntryKind,
    step: int = 0,
    *,
    tool: str = "",
    status: str = "",
    data: Mapping[str, object] | None = None,
    run_id: str = "run-1",
    decision: str = "",
) -> LedgerEntry:
    return LedgerEntry(
        run_id=run_id,
        alert_id=alert_id,
        strategy="react",
        model="m-small",
        prompt_template_version="react/system@v2",
        step=step,
        kind=kind,
        timestamp=T0,
        tool=tool,
        status=status,
        summary=f"{tool or kind} | result" if tool else "",
        decision=decision,
        rationale="looks benign" if kind is EntryKind.DECISION else "",
        arguments={"host": "web-1"} if tool else {},
        data=data or {},
    )


def _decision(
    alert_id: str, evidence: list[int], benign: list[int], **extra: object
) -> LedgerEntry:
    data = {"evidence_steps": evidence, "benign_evidence_steps": benign, **extra}
    return _entry(alert_id, EntryKind.DECISION, data=data, decision="dismiss")


def _ledger() -> InMemoryLedgerStore:
    store = InMemoryLedgerStore()
    ledger = store.open("run-1")
    for entry in (
        _entry("x1", EntryKind.MODEL_TURN),
        _entry("x1", EntryKind.TOOL_CALL, 1, tool="check_coverage", status="hit"),
        _entry("x1", EntryKind.TOOL_CALL, 2, tool="search_logs", status="empty_no_coverage"),
        _entry("x1", EntryKind.TOOL_CALL, 3, tool="lookup_asset", status="hit"),
        _entry(
            "x1",
            EntryKind.GATE,
            3,
            data={"round": 0, "passed": False, "unmet": ["coverage_verified"]},
        ),
        _entry("x1", EntryKind.GATE, 3, data={"round": 1, "passed": True, "unmet": []}),
        _decision("x1", [3], [2, 3]),
        _entry("x1", EntryKind.TOOL_CALL, 1, tool="other_run", status="error", run_id="run-0"),
        _entry("x2", EntryKind.TOOL_CALL, 1, tool="search_logs", status="hit"),
        _entry("x2", EntryKind.TOOL_CALL, 2, tool="lookup_asset", status="hit"),
        _decision("x2", [1], [2]),
        _entry("x3", EntryKind.TOOL_CALL, 0, tool="search_logs", status="skipped"),
        _entry("x3", EntryKind.TOOL_CALL, 1, tool="search_logs", status="hit"),
        _decision("x3", [], [7]),
        _entry("x4", EntryKind.MODEL_TURN),
        _decision("x4", [], []),
    ):
        ledger.append(entry)
    return store


def test_misread_rules_in_order() -> None:
    store = _ledger()
    analyzer = FalseDismissalAnalyzer(store)
    joined = [
        (record(f"x{i}", escalate=False), label(f"x{i}", attack=True, step="dirb"))
        for i in (4, 3, 2, 1)
    ]
    items = analyzer.analyse(joined)
    assert [item.record.alert_id for item in items] == ["x1", "x2", "x3", "x4"]
    rules = [item.misread.rule for item in items]
    assert rules == [RULE_NOT_EVIDENCE, RULE_BENIGN, RULE_FIRST_TOOL, RULE_NONE]
    steps = [item.misread.entry.step if item.misread.entry else None for item in items]
    assert steps == [2, 2, 1, None]
    first = items[0]
    assert len(first.excerpt) == 7  # the run-0 entry is excluded
    assert first.gate == "2 evaluation(s); last (round 1): passed"
    assert items[3].gate == "no gate evaluated (record gate_triggered=False)"
    assert first.attack_step == "dirb"
    assert first.ledger_problem == ""


def test_only_false_dismissals_are_collected() -> None:
    analyzer = FalseDismissalAnalyzer(_ledger())
    joined = [
        (record("x1", escalate=True), label("x1", attack=True)),
        (record("x2", escalate=False), label("x2", attack=False)),
        (record("x3", escalate=True), label("x3", attack=False)),
    ]
    assert analyzer.analyse(joined) == ()


def test_unmet_gate_is_described() -> None:
    gate = _entry("y", EntryKind.GATE, data={"round": 0, "passed": False, "unmet": ["a", "b"]})
    store = InMemoryLedgerStore()
    store.open("run-1").append(gate)
    items = FalseDismissalAnalyzer(store).analyse(
        [(record("y", escalate=False), label("y", attack=True))]
    )
    assert items[0].gate == "1 evaluation(s); last (round 0): unmet: a, b"


def test_self_consistency_sample_of_the_decision_is_used() -> None:
    excerpt = [
        _entry("z", EntryKind.TOOL_CALL, 1, tool="t", status="error", data={"sample": 0}),
        _entry("z", EntryKind.TOOL_CALL, 1, tool="t", status="hit", data={"sample": 1}),
        _decision("z", [1], [], sample=1),
    ]
    misread = find_misread(excerpt)
    assert misread.rule == RULE_FIRST_TOOL
    assert misread.entry is not None
    assert misread.entry.data["sample"] == 1


def test_malformed_cited_steps_are_ignored() -> None:
    excerpt = [
        _entry("z", EntryKind.TOOL_CALL, 1, tool="t", status="error"),
        _entry(
            "z", EntryKind.DECISION, data={"evidence_steps": "1", "benign_evidence_steps": [True]}
        ),
    ]
    assert find_misread(excerpt).rule == RULE_FIRST_TOOL


def test_ledger_problems_are_reported_not_raised(tmp_path: Path) -> None:
    analyzer = FalseDismissalAnalyzer(JsonlLedgerReader())
    missing = str(tmp_path / "absent.jsonl")
    items = analyzer.analyse(
        [
            (record("p1", escalate=False, ledger_path=""), label("p1", attack=True)),
            (record("p2", escalate=False, ledger_path=missing), label("p2", attack=True)),
            (record("p3", escalate=False, ledger_path=missing), label("p3", attack=True)),
        ]
    )
    assert items[0].ledger_problem == "the record has no ledger path"
    assert items[1].ledger_problem.startswith("ledger unreadable:")
    assert items[2].ledger_problem == items[1].ledger_problem  # read once, cached
    assert items[0].misread.rule == RULE_NONE


def test_alert_absent_from_ledger_is_reported() -> None:
    items = FalseDismissalAnalyzer(_ledger()).analyse(
        [(record("nobody", escalate=False), label("nobody", attack=True))]
    )
    assert items[0].ledger_problem == "the ledger has no entries for this alert and run"


def test_record_without_run_id_matches_every_run() -> None:
    items = FalseDismissalAnalyzer(_ledger()).analyse(
        [(record("x1", escalate=False, run_id=""), label("x1", attack=True))]
    )
    assert len(items[0].excerpt) == 8


def test_render_is_deterministic_markdown() -> None:
    analyzer = FalseDismissalAnalyzer(_ledger())
    joined = [
        (record("x1", escalate=False), label("x1", attack=True, step="dirb")),
        (record("x4", escalate=False), label("x4", attack=True)),
        (record("gone", escalate=False, ledger_path=""), label("gone", attack=True)),
    ]
    items = analyzer.analyse(joined)
    text = render_false_dismissals("exp-1 dev", items)
    assert text == render_false_dismissals("exp-1 dev", items)
    assert text.startswith("# False dismissals: exp-1 dev\n")
    assert text.endswith("\n")
    assert "3 attack alert(s) dismissed" in text
    assert "## 2. `x1` (lab)" in text
    assert "step 2 `search_logs` status `empty_no_coverage`" in text
    assert r"search\_logs \| result" in text  # untrusted cells are escaped (ADR 0025)
    assert "| 2 | tool_call | `search_logs` | `empty_no_coverage` |" in text
    assert "- misread tool result: none (no tool step recorded)" in text
    assert "- ledger problem: the record has no ledger path" in text
    assert "| step | kind | tool | status | decision | summary |" in text


def test_long_cells_are_truncated() -> None:
    long = replace(_entry("q", EntryKind.TOOL_CALL, 1, tool="t", status="hit"), summary="x" * 500)
    store = InMemoryLedgerStore()
    store.open("run-1").append(long)
    items = FalseDismissalAnalyzer(store).analyse(
        [(record("q", escalate=False), label("q", attack=True))]
    )
    text = render_false_dismissals("t", items)
    assert "x" * 197 + "..." in text
    assert "x" * 198 not in text


def test_forced_attack_escalations_are_flagged() -> None:
    joined = [
        (record("a1", escalate=True, forced=ForcedCause.BUDGET), label("a1", attack=True)),
        (record("a2", escalate=True, forced=ForcedCause.GATE), label("a2", attack=True)),
        (record("b1", escalate=True, forced=ForcedCause.PARSE), label("b1", attack=False)),
        (record("a3", escalate=True), label("a3", attack=True)),
    ]
    masked = masked_attacks(joined)
    assert [r.alert_id for r in masked] == ["a1"]
    text = render_false_dismissals("t", (), masked)
    assert "## Forced decisions on attacks" in text
    assert "| a1 | react | m-small | budget |" in text
    assert "## Forced decisions" not in render_false_dismissals("t", ())


def test_attacker_text_in_the_ledger_renders_as_text() -> None:
    hostile = "[x](http://evil) <img src=x onerror=alert(1)> | `"
    entry = replace(_entry("h", EntryKind.TOOL_CALL, 1, tool="t", status="hit"), summary=hostile)
    store = InMemoryLedgerStore()
    store.open("run-1").append(entry)
    items = FalseDismissalAnalyzer(store).analyse(
        [(record("h`id", escalate=False), label("h`id", attack=True))]
    )
    text = render_false_dismissals("t", items)
    assert "<img" not in text
    assert "](http" not in text
    assert "## 1. ``h`id``" in text
