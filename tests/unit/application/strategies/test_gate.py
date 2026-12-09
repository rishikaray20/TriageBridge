"""Exhaustive truth table of the evidence-sufficiency gate, plus checklist unions."""

from __future__ import annotations

import itertools
from datetime import timedelta

import pytest

from tests.builders import alert
from tests.unit.application.strategies.support import (
    ALERT,
    AUTH,
    checklist,
    coverage_result,
    result,
)
from triagebench.application.strategies.checklist import (
    Checklist,
    GroupRequirements,
    RequiredCheck,
)
from triagebench.application.strategies.gate import EvidenceSufficiencyGate
from triagebench.application.strategies.protocol import ParsedDecision
from triagebench.application.strategies.steps import InvestigationStep
from triagebench.domain.alert import Alert
from triagebench.domain.errors import InvariantViolationError
from triagebench.domain.investigation import ToolResult
from triagebench.domain.query import QueryStatus
from triagebench.domain.telemetry import EventDataset
from triagebench.domain.time import TimeWindow
from triagebench.domain.triage import GateRequirement, TriageDecision

pytestmark = pytest.mark.unit

DEFAULT_ALERT = alert("a-2", groups=("no_such_group",))
BEFORE = TimeWindow.around(
    ALERT.timestamp - timedelta(hours=5), timedelta(hours=1), timedelta(hours=1)
)

COVERAGE = ("verified", "missing", "wrong_host", "window_excludes_alert", "missing_source")
POSITIVE = ("positive_hit", "non_positive_hit", "derived_hit", "none", "nonexistent_step")
EMPTY = ("with_coverage", "no_coverage", "error", "unsupported", "none")
CHECKLIST = ("satisfied", "missing", "error_only", "default_group")


def _coverage_steps(state: str) -> list[ToolResult]:
    return {
        "verified": [coverage_result()],
        "missing": [],
        "wrong_host": [coverage_result(host="db-1")],
        "window_excludes_alert": [coverage_result(window=BEFORE)],
        "missing_source": [
            coverage_result(sources=(EventDataset.SYSLOG,)),
        ],
    }[state]


def _checklist_steps(state: str) -> tuple[Alert, list[ToolResult]]:
    if state == "default_group":
        return DEFAULT_ALERT, [result("search_events")]
    return ALERT, {
        "satisfied": [result("logon_timeline")],
        "missing": [],
        "error_only": [result("logon_timeline", QueryStatus.ERROR, text="boom")],
    }[state]


_EMPTY_STATUS = {
    "with_coverage": QueryStatus.EMPTY_WITH_COVERAGE,
    "no_coverage": QueryStatus.EMPTY_NO_COVERAGE,
    "error": QueryStatus.ERROR,
    "unsupported": QueryStatus.UNSUPPORTED,
}


def _scenario(
    coverage: str, positive: str, empty: str, check: str
) -> tuple[Alert, list[InvestigationStep], ParsedDecision]:
    target, results = _checklist_steps(check)
    results = [*_coverage_steps(coverage), *results]
    benign: list[int] = []
    evidence: list[int] = []
    if positive in {"positive_hit", "non_positive_hit"}:
        tool = "enrich_entity" if positive == "positive_hit" else "process_tree"
        results.append(result(tool))
        benign.append(len(results))
    elif positive == "derived_hit":
        # An address class (enrich_entity on an undocumented IP) is a fact, not evidence.
        results.append(result("enrich_entity", derived=True))
        benign.append(len(results))
    elif positive == "nonexistent_step":
        benign.append(99)
    if empty != "none":
        results.append(result("count_events", _EMPTY_STATUS[empty]))
        evidence.append(len(results))
    steps = [InvestigationStep(n, r) for n, r in enumerate(results, start=1)]
    parsed = ParsedDecision(TriageDecision.DISMISS, "r", tuple(evidence), tuple(benign))
    return target, steps, parsed


def _expected(coverage: str, positive: str, empty: str, check: str) -> set[GateRequirement]:
    unmet: set[GateRequirement] = set()
    if coverage != "verified":
        unmet.add(GateRequirement.COVERAGE_VERIFIED)
    if positive != "positive_hit":
        unmet.add(GateRequirement.POSITIVE_BENIGN_EVIDENCE)
    if empty in {"no_coverage", "error", "unsupported"}:
        unmet.add(GateRequirement.EMPTY_RESULTS_COVERED)
    if check in {"missing", "error_only"}:
        unmet.add(GateRequirement.CHECKLIST_SATISFIED)
    return unmet


CASES = list(itertools.product(COVERAGE, POSITIVE, EMPTY, CHECKLIST))


@pytest.mark.parametrize(("coverage", "positive", "empty", "check"), CASES)
def test_gate_truth_table(coverage: str, positive: str, empty: str, check: str) -> None:
    target, steps, parsed = _scenario(coverage, positive, empty, check)
    gate = EvidenceSufficiencyGate(checklist())
    outcome = gate.evaluate(target, steps, parsed, round_index=1)
    expected = _expected(coverage, positive, empty, check)
    assert set(outcome.unmet) == expected
    assert len(outcome.messages) == len(outcome.unmet)
    assert outcome.passed is (not expected)
    assert outcome.round_index == 1


def test_truth_table_is_complete() -> None:
    assert len(CASES) == 5 * 5 * 5 * 4


def test_messages_say_what_to_do() -> None:
    target, steps, parsed = _scenario("missing", "nonexistent_step", "no_coverage", "missing")
    messages = EvidenceSufficiencyGate(checklist()).evaluate(target, steps, parsed).messages
    coverage, positive, empty, check = messages
    assert 'check_coverage with host="web-1"' in coverage
    assert 'sources=["system.auth"]' in coverage
    # a concrete window around the alert (regression: models ended windows at the alert)
    assert (ALERT.timestamp - timedelta(hours=1)).isoformat() in coverage
    assert (ALERT.timestamp + timedelta(hours=1)).isoformat() in coverage
    assert "benign_evidence_steps" in positive
    assert "[99]" in positive
    assert "1 (empty_no_coverage)" in empty
    assert "logon_timeline" in check
    assert "sshd" in check


@pytest.mark.parametrize(
    ("end_offset", "verified"),
    [(timedelta(0), True), (timedelta(seconds=-1), False), (timedelta(hours=1), True)],
)
def test_coverage_window_ending_at_the_alert_counts(end_offset: timedelta, verified: bool) -> None:
    # Regression (ADR 0023): `[start, end)` excluded a window that ends at the alert time,
    # which is how models naturally ask for "coverage up to the alert".
    end = ALERT.timestamp + end_offset
    window = TimeWindow(end - timedelta(hours=2), end)
    steps = [InvestigationStep(1, coverage_result(window=window))]
    parsed = ParsedDecision(TriageDecision.DISMISS, "r")
    outcome = EvidenceSufficiencyGate(checklist()).evaluate(ALERT, steps, parsed)
    assert (GateRequirement.COVERAGE_VERIFIED not in outcome.unmet) is verified


def test_coverage_error_result_does_not_verify() -> None:
    errored = ToolResult(
        tool="check_coverage",
        status=QueryStatus.ERROR,
        text="x",
        host="web-1",
        window=coverage_result().window,
    )
    lists = Checklist(1, frozenset({"x"}), {"default": GroupRequirements()})
    parsed = ParsedDecision(TriageDecision.DISMISS, "r")
    outcome = EvidenceSufficiencyGate(lists).evaluate(
        DEFAULT_ALERT, [InvestigationStep(1, errored)], parsed
    )
    assert GateRequirement.COVERAGE_VERIFIED in outcome.unmet


def test_check_with_source_needs_that_source() -> None:
    lists = Checklist(
        1,
        frozenset({"search_events"}),
        {"default": GroupRequirements((RequiredCheck("search_events", AUTH),))},
    )
    gate = EvidenceSufficiencyGate(lists)
    parsed = ParsedDecision(TriageDecision.DISMISS, "r")
    wrong = [InvestigationStep(1, result("search_events", sources=(EventDataset.SYSLOG,)))]
    right = [InvestigationStep(1, result("search_events", sources=(AUTH,)))]
    assert GateRequirement.CHECKLIST_SATISFIED in gate.evaluate(DEFAULT_ALERT, wrong, parsed).unmet
    assert (
        GateRequirement.CHECKLIST_SATISFIED not in gate.evaluate(DEFAULT_ALERT, right, parsed).unmet
    )


class TestChecklist:
    def test_requirements_are_the_union_of_matched_groups(self) -> None:
        lists = Checklist(
            2,
            frozenset({"a"}),
            {
                "g1": GroupRequirements((RequiredCheck("b"), RequiredCheck("a")), (AUTH,)),
                "g2": GroupRequirements((RequiredCheck("a"),), (EventDataset.SYSLOG,)),
                "default": GroupRequirements((RequiredCheck("z"),)),
            },
        )
        required = lists.requirements_for(["g2", "unknown", "g1", "g2"])
        assert required.matched_groups == ("g2", "g1")
        assert [c.tool for c in required.checks] == ["a", "b"]
        assert set(required.sources) == {AUTH, EventDataset.SYSLOG}

    def test_default_when_nothing_matches(self) -> None:
        required = checklist().requirements_for(["x"])
        assert required.matched_groups == ("default",)

    @pytest.mark.parametrize(
        ("version", "tools", "groups"),
        [
            (0, frozenset({"a"}), {"default": GroupRequirements()}),
            (1, frozenset(), {"default": GroupRequirements()}),
            (1, frozenset({"a"}), {"g": GroupRequirements()}),
        ],
    )
    def test_invariants(
        self, version: int, tools: frozenset[str], groups: dict[str, GroupRequirements]
    ) -> None:
        with pytest.raises(InvariantViolationError):
            Checklist(version, tools, groups)

    def test_check_needs_a_tool_and_describes_itself(self) -> None:
        with pytest.raises(InvariantViolationError):
            RequiredCheck(" ")
        # The message uses the real argument syntax (regression: `source=` did not exist).
        assert RequiredCheck("t", AUTH).describe() == 't with sources=["system.auth"]'
        assert RequiredCheck("t").describe() == "t"


def test_without_named_sources_some_source_must_be_verified_complete() -> None:
    lists = Checklist(1, frozenset({"x"}), {"default": GroupRequirements()})
    gate = EvidenceSufficiencyGate(lists)
    parsed = ParsedDecision(TriageDecision.DISMISS, "r")
    verified = coverage_result(host=DEFAULT_ALERT.host.name)
    incomplete = ToolResult(
        tool="check_coverage",
        status=QueryStatus.HIT,
        text="gaps everywhere",
        row_count=3,
        window=verified.window,
        host=DEFAULT_ALERT.host.name,
        sources=(AUTH,),
        coverage_verified=(),
    )
    unmet = gate.evaluate(DEFAULT_ALERT, [InvestigationStep(1, incomplete)], parsed).unmet
    assert GateRequirement.COVERAGE_VERIFIED in unmet
    unmet = gate.evaluate(DEFAULT_ALERT, [InvestigationStep(1, verified)], parsed).unmet
    assert GateRequirement.COVERAGE_VERIFIED not in unmet
