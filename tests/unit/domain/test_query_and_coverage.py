"""The negative-evidence rule: an EMPTY result is impossible without stated coverage."""

from __future__ import annotations

from datetime import timedelta

import pytest

from tests.builders import T0, WINDOW, event
from triagebench.domain.coverage import CoverageReport, SourceCoverage
from triagebench.domain.errors import InvariantViolationError
from triagebench.domain.query import FieldFilter, QueryResult, QueryStatus, TelemetryQuerySpec
from triagebench.domain.telemetry import EventDataset
from triagebench.domain.time import TimeWindow
from triagebench.domain.triage import EvidenceItem, TriageDecision, TriageOutcome

pytestmark = pytest.mark.unit

HOUR = timedelta(hours=1)
SPEC = TelemetryQuerySpec(scenario_id="lab", window=WINDOW, sources=(EventDataset.AUTH,))


def covered(count: int = 10) -> CoverageReport:
    return CoverageReport(WINDOW, (SourceCoverage(EventDataset.AUTH, WINDOW, count),), HOUR)


def gappy() -> CoverageReport:
    gap = TimeWindow(T0, T0 + HOUR)
    return CoverageReport(WINDOW, (SourceCoverage(EventDataset.AUTH, WINDOW, 5, (gap,)),), HOUR)


class TestCoverage:
    def test_zero_events_means_whole_window_is_a_gap(self) -> None:
        entry = SourceCoverage(EventDataset.AUTH, WINDOW, 0)
        assert entry.gaps == (WINDOW,)
        assert not entry.has_data
        assert not entry.is_complete
        assert entry.gap_duration == WINDOW.duration

    def test_complete_only_without_gaps(self) -> None:
        assert covered().is_complete
        assert not gappy().is_complete
        assert gappy().missing == gappy().entries
        assert covered(3).total_events == 3

    def test_gap_must_lie_inside_window(self) -> None:
        outside = TimeWindow(WINDOW.end, WINDOW.end + HOUR)
        with pytest.raises(InvariantViolationError, match="outside"):
            SourceCoverage(EventDataset.AUTH, WINDOW, 1, (outside,))

    def test_report_invariants(self) -> None:
        with pytest.raises(InvariantViolationError):
            CoverageReport(WINDOW, (), HOUR)
        with pytest.raises(InvariantViolationError):
            CoverageReport(WINDOW, covered().entries, timedelta(0))
        other = TimeWindow(T0, T0 + HOUR)
        with pytest.raises(InvariantViolationError, match="differs"):
            CoverageReport(WINDOW, (SourceCoverage(EventDataset.AUTH, other, 1),), HOUR)
        with pytest.raises(InvariantViolationError):
            SourceCoverage(EventDataset.AUTH, WINDOW, -1)


class TestQueryResult:
    def test_empty_status_is_derived_from_coverage(self) -> None:
        assert QueryResult.empty(SPEC, covered()).status is QueryStatus.EMPTY_WITH_COVERAGE
        assert QueryResult.empty(SPEC, gappy()).status is QueryStatus.EMPTY_NO_COVERAGE

    @pytest.mark.parametrize(
        "status", [QueryStatus.EMPTY_WITH_COVERAGE, QueryStatus.EMPTY_NO_COVERAGE]
    )
    def test_empty_without_coverage_is_impossible(self, status: QueryStatus) -> None:
        with pytest.raises(InvariantViolationError, match="coverage"):
            QueryResult(status=status, query=SPEC)

    def test_empty_status_must_match_coverage(self) -> None:
        with pytest.raises(InvariantViolationError, match="requires status"):
            QueryResult(status=QueryStatus.EMPTY_WITH_COVERAGE, query=SPEC, coverage=gappy())

    def test_empty_cannot_have_rows(self) -> None:
        with pytest.raises(InvariantViolationError):
            QueryResult(QueryStatus.EMPTY_WITH_COVERAGE, SPEC, (event(),), 1, False, covered())

    def test_hit_requires_rows_and_tracks_truncation(self) -> None:
        result = QueryResult.hit(SPEC, (event(),), row_count=5)
        assert result.truncated
        assert not QueryResult.hit(SPEC, (event(),), row_count=1).truncated
        with pytest.raises(InvariantViolationError, match="HIT"):
            QueryResult(status=QueryStatus.HIT, query=SPEC)

    def test_truncated_flag_must_be_consistent(self) -> None:
        with pytest.raises(InvariantViolationError, match="truncated"):
            QueryResult(QueryStatus.HIT, SPEC, (event(),), 1, truncated=True)
        with pytest.raises(InvariantViolationError, match="smaller"):
            QueryResult(QueryStatus.HIT, SPEC, (event(), event("e-2")), 1)

    def test_failures_need_detail_and_no_rows(self) -> None:
        assert QueryResult.unsupported(SPEC, "field x").detail == "field x"
        assert QueryResult.error(SPEC, "timeout").status is QueryStatus.ERROR
        with pytest.raises(InvariantViolationError, match="detail"):
            QueryResult(status=QueryStatus.ERROR, query=SPEC)
        with pytest.raises(InvariantViolationError, match="rows"):
            QueryResult(QueryStatus.UNSUPPORTED, SPEC, (event(),), 1, detail="x")

    def test_query_echo(self) -> None:
        assert QueryResult.empty(SPEC, covered()).query is SPEC
        assert QueryStatus.EMPTY_NO_COVERAGE.is_empty
        assert not QueryStatus.HIT.is_empty


class TestQuerySpec:
    def test_validation(self) -> None:
        with pytest.raises(InvariantViolationError, match="source"):
            TelemetryQuerySpec("lab", WINDOW, ())
        with pytest.raises(InvariantViolationError, match="limit"):
            TelemetryQuerySpec("lab", WINDOW, (EventDataset.AUTH,), limit=0)
        with pytest.raises(InvariantViolationError):
            FieldFilter(" ", "x")


def test_phase_two_types_are_constructible() -> None:
    outcome = TriageOutcome(
        alert_id="a-1",
        decision=TriageDecision.ESCALATE,
        evidence=(EvidenceItem("no coverage", QueryResult.empty(SPEC, gappy())),),
        rationale="cannot rule out",
        strategy="evidence-gate",
        model="local",
    )
    assert outcome.decision is TriageDecision.ESCALATE
