from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from tests.builders import T0, alert, event
from triagebench.domain.coverage import CoverageReport, SourceCoverage
from triagebench.domain.errors import InvariantViolationError
from triagebench.domain.investigation import InvestigationContext, TimeHorizon, ToolResult
from triagebench.domain.ledger import GENESIS_HASH, EntryKind, LedgerEntry
from triagebench.domain.query import (
    CountResult,
    FieldCount,
    QueryStatus,
    TelemetryQuerySpec,
)
from triagebench.domain.telemetry import EventDataset
from triagebench.domain.time import TimeWindow
from triagebench.domain.triage import (
    ForcedCause,
    GateRequirement,
    GateResult,
    TriageDecision,
    TriageOutcome,
)

pytestmark = pytest.mark.unit

AT = T0 + timedelta(hours=1)


class TestHorizonAndContext:
    def test_defaults_and_validation(self) -> None:
        window = TimeHorizon().window_for(AT)
        assert (window.start, window.end) == (AT - timedelta(hours=24), AT + timedelta(hours=1))
        assert TimeHorizon(look_ahead=timedelta(0)).window_for(AT).end > AT
        with pytest.raises(InvariantViolationError):
            TimeHorizon(look_back=timedelta(0))
        with pytest.raises(InvariantViolationError):
            TimeHorizon(look_ahead=timedelta(seconds=-1))

    def test_clamp(self) -> None:
        context = InvestigationContext(alert(at=AT))
        allowed = context.window
        assert context.scenario_id == "lab"
        assert context.clamp(None, None) == allowed
        future = context.clamp(AT + timedelta(days=3), AT + timedelta(days=4))
        assert future == allowed
        inside = context.clamp(AT - timedelta(hours=2), AT + timedelta(days=9))
        assert inside == TimeWindow(AT - timedelta(hours=2), allowed.end)
        assert context.clamp(AT, AT - timedelta(hours=1)) == allowed


class TestToolResult:
    def test_summary_and_freezing(self) -> None:
        result = ToolResult(
            "search_events",
            QueryStatus.HIT,
            "rows",
            row_count=3,
            truncated=True,
            query_echo={"host": "web-1"},
            sources=(EventDataset.AUTH,),
            coverage_verified=(EventDataset.AUTH,),
        )
        assert result.summary == "search_events: hit rows=3 (truncated)"
        assert result.query_echo["host"] == "web-1"

    @pytest.mark.parametrize(
        "kwargs",
        [
            {"tool": " "},
            {"row_count": -1},
            {"status": QueryStatus.HIT, "row_count": 0},
            {"status": QueryStatus.ERROR, "row_count": 2},
            {"status": QueryStatus.EMPTY_WITH_COVERAGE, "truncated": True},
            {"coverage_verified": (EventDataset.AUTH,)},
        ],
    )
    def test_invariants(self, kwargs: dict[str, object]) -> None:
        base: dict[str, object] = {"tool": "t", "status": QueryStatus.ERROR, "text": "x"}
        with pytest.raises(InvariantViolationError):
            ToolResult(**(base | kwargs))  # type: ignore[arg-type]


def _entry(**overrides: object) -> LedgerEntry:
    values: dict[str, object] = {
        "run_id": "run-1",
        "alert_id": "a-1",
        "strategy": "react",
        "model": "m",
        "prompt_template_version": "react/system@v1",
        "step": 1,
        "kind": EntryKind.TOOL_CALL,
        "timestamp": datetime(2030, 1, 1, tzinfo=UTC),
        "tool": "search_events",
        "arguments": {"host": "web-1", "list": [1, 2]},
        "data": {"nested": {"k": ["v"]}},
    }
    return LedgerEntry(**(values | overrides))  # type: ignore[arg-type]


class TestLedgerEntry:
    def test_chain_and_hash(self) -> None:
        first = _entry().chained(GENESIS_HASH)
        second = _entry(step=2).chained(first.entry_hash)
        assert first.prev_hash == GENESIS_HASH
        assert first.entry_hash == first.compute_hash()
        assert second.prev_hash == first.entry_hash
        assert first.entry_hash != second.entry_hash
        assert first.to_dict()["arguments"] == {"host": "web-1", "list": [1, 2]}
        assert first.to_dict()["kind"] == "tool_call"

    def test_any_change_changes_the_hash(self) -> None:
        base = _entry().chained(GENESIS_HASH)
        assert _entry(summary="x").chained(GENESIS_HASH).entry_hash != base.entry_hash
        assert _entry().chained("1" * 64).entry_hash != base.entry_hash

    @pytest.mark.parametrize(
        "overrides", [{"run_id": " "}, {"strategy": ""}, {"step": -1}, {"prompt_tokens": -1}]
    )
    def test_invariants(self, overrides: dict[str, object]) -> None:
        with pytest.raises(InvariantViolationError):
            _entry(**overrides)

    def test_naive_timestamp_rejected(self) -> None:
        with pytest.raises(InvariantViolationError):
            _entry(timestamp=datetime(2030, 1, 1))  # noqa: DTZ001


class TestTriageTypes:
    def test_gate_result(self) -> None:
        assert GateResult(()).passed
        failed = GateResult((GateRequirement.COVERAGE_VERIFIED,), ("run check_coverage",))
        assert not failed.passed

    def test_outcome_invariants(self) -> None:
        ok = TriageOutcome(
            "a",
            TriageDecision.ESCALATE,
            (),
            "r",
            "s",
            "m",
            forced=True,
            forced_reason="gate",
            forced_cause=ForcedCause.GATE,
            score=0.5,
        )
        assert ok.forced
        with pytest.raises(InvariantViolationError):
            TriageOutcome(
                "a", TriageDecision.DISMISS, (), "r", "s", "m", forced=True, forced_reason="x"
            )
        with pytest.raises(InvariantViolationError):
            TriageOutcome("a", TriageDecision.ESCALATE, (), "r", "s", "m", forced=True)
        with pytest.raises(InvariantViolationError, match="forced_cause"):
            TriageOutcome(
                "a", TriageDecision.ESCALATE, (), "r", "s", "m", forced=True, forced_reason="x"
            )
        with pytest.raises(InvariantViolationError, match="forced_cause"):
            TriageOutcome(
                "a", TriageDecision.ESCALATE, (), "r", "s", "m", forced_cause=ForcedCause.TIE
            )
        with pytest.raises(InvariantViolationError):
            TriageOutcome("a", TriageDecision.ESCALATE, (), "r", "s", "m", steps=-1)
        with pytest.raises(InvariantViolationError):
            TriageOutcome("a", TriageDecision.ESCALATE, (), "r", "s", "m", score=1.5)


def _spec(**overrides: object) -> TelemetryQuerySpec:
    values: dict[str, object] = {
        "scenario_id": "lab",
        "window": TimeWindow(T0, T0 + timedelta(hours=1)),
        "sources": (EventDataset.AUTH,),
    }
    return TelemetryQuerySpec(**(values | overrides))  # type: ignore[arg-type]


def _coverage(*, complete: bool) -> CoverageReport:
    window = TimeWindow(T0, T0 + timedelta(hours=1))
    entry = SourceCoverage(EventDataset.AUTH, window, 5 if complete else 0)
    return CoverageReport(window, (entry,), timedelta(minutes=60))


class TestQueryAdditions:
    def test_text_must_not_be_blank(self) -> None:
        assert _spec(text="failed password").text == "failed password"
        with pytest.raises(InvariantViolationError):
            _spec(text="  ")

    def test_count_result_statuses(self) -> None:
        spec = _spec()
        hit = CountResult(QueryStatus.HIT, spec, "user.name", (FieldCount("root", 3),), 3)
        assert hit.buckets[0].count == 3
        CountResult(QueryStatus.EMPTY_WITH_COVERAGE, spec, "f", coverage=_coverage(complete=True))
        CountResult(QueryStatus.EMPTY_NO_COVERAGE, spec, "f", coverage=_coverage(complete=False))
        CountResult(QueryStatus.ERROR, spec, "f", detail="boom")

    @pytest.mark.parametrize(
        "kwargs",
        [
            {"status": QueryStatus.HIT},
            {"status": QueryStatus.EMPTY_WITH_COVERAGE, "total": 1},
            {"status": QueryStatus.EMPTY_WITH_COVERAGE},
            {"status": QueryStatus.EMPTY_WITH_COVERAGE, "coverage": "incomplete"},
            {"status": QueryStatus.ERROR},
            {"status": QueryStatus.UNSUPPORTED, "total": 2, "detail": "x"},
        ],
    )
    def test_count_result_invariants(self, kwargs: dict[str, object]) -> None:
        if kwargs.get("coverage") == "incomplete":
            kwargs = kwargs | {"coverage": _coverage(complete=False)}
        with pytest.raises(InvariantViolationError):
            CountResult(query=_spec(), field="f", **kwargs)  # type: ignore[arg-type]


def test_event_builder_still_valid() -> None:
    assert event().dataset is EventDataset.AUTH


def test_only_a_hit_can_be_derived() -> None:
    with pytest.raises(InvariantViolationError, match="derived"):
        ToolResult(
            tool="enrich_entity", status=QueryStatus.EMPTY_NO_COVERAGE, text="x", derived=True
        )
