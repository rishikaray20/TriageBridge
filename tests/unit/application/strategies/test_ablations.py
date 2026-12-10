"""E3 ablations: gate requirement subsets, coverage-blind view, same-context review."""

from __future__ import annotations

import json
from collections.abc import Mapping

import pytest

from tests.fakes_llm import Step, call, decision
from tests.unit.application.strategies.support import (
    ALERT,
    AUTH,
    Harness,
    StubTool,
    build,
    checklist,
    default_tools,
    result,
)
from triagebench.application.strategies.ablation import (
    COVERAGE_BLIND_SYSTEM,
    check_gate_feasible,
    missing_tools,
    system_template,
    view_conflicts,
)
from triagebench.application.strategies.evidence import step_summaries
from triagebench.application.strategies.gate import EvidenceSufficiencyGate
from triagebench.application.strategies.protocol import ParsedDecision
from triagebench.application.strategies.steps import InvestigationStep
from triagebench.application.strategies.views import (
    BLIND_EMPTY_STATUS,
    BLIND_EMPTY_TEXT,
    FULL_VIEW,
    CoverageBlindView,
    StatusView,
    view_for,
)
from triagebench.domain.errors import ConfigurationError
from triagebench.domain.ledger import EntryKind
from triagebench.domain.llm import Role
from triagebench.domain.query import QueryStatus
from triagebench.domain.triage import ForcedCause, GateRequirement, TriageDecision

pytestmark = pytest.mark.unit

UNCOVERED_TEXT = "No matching events, BUT coverage is incomplete. Absence here is NOT evidence."
THOUGHT = "UNIQUE-REASONING-TEXT looks routine"
RATIONALE = "UNIQUE-RATIONALE-TEXT admin logon"
ALL_TOOLS = tuple(sorted(tool.name for tool in default_tools()))
WITHOUT_COVERAGE = [name for name in ALL_TOOLS if name != "check_coverage"]
NO_RULE = ["positive_benign_evidence", "checklist_satisfied"]
RULE_OFF: dict[str, object] = {"status_view": "coverage_blind", "gate_requirements": NO_RULE}
# A dismissal that cites an uncovered empty search and never checks coverage.
UNCOVERED_SCRIPT: list[Step] = [
    call("logon_timeline"),
    call("search_events"),
    THOUGHT,
    decision("dismiss", RATIONALE, evidence=[1, 2], benign=[1]),
]
GOOD_SCRIPT: list[Step] = [
    call("check_coverage"),
    call("logon_timeline"),
    THOUGHT,
    decision("dismiss", RATIONALE, evidence=[1, 2], benign=[2]),
]


def _challenge(verdict: str, argument: str = "could be a stolen key") -> str:
    return json.dumps({"verdict": verdict, "argument": argument})


def _uncovered_tools() -> list[StubTool]:
    tools = [t for t in default_tools() if t.name != "search_events"]
    empty = result("search_events", QueryStatus.EMPTY_NO_COVERAGE, (AUTH,), UNCOVERED_TEXT)
    return [*tools, StubTool("search_events", empty)]


def _decision_data(h: Harness) -> Mapping[str, object]:
    (entry,) = h.entries(EntryKind.DECISION)
    return entry.data


def _shown(h: Harness, request: int = -1) -> str:
    return "\n".join(m.content for m in h.model.requests[request].messages)


class TestViews:
    @pytest.mark.parametrize(
        "status", [QueryStatus.EMPTY_WITH_COVERAGE, QueryStatus.EMPTY_NO_COVERAGE]
    )
    def test_blind_view_merges_empty_statuses_and_hides_their_text(
        self, status: QueryStatus
    ) -> None:
        shown = CoverageBlindView().show(result("search_events", status, text=UNCOVERED_TEXT))
        assert (shown.status, shown.text) == (BLIND_EMPTY_STATUS, BLIND_EMPTY_TEXT)

    @pytest.mark.parametrize("status", [QueryStatus.HIT, QueryStatus.ERROR])
    def test_blind_view_keeps_other_results(self, status: QueryStatus) -> None:
        shown = CoverageBlindView().show(result("search_events", status, text="rows"))
        assert (shown.status, shown.text) == (str(status), "rows")

    def test_full_view_is_unchanged_and_views_are_named(self) -> None:
        shown = FULL_VIEW.show(result("x", QueryStatus.EMPTY_NO_COVERAGE, text=UNCOVERED_TEXT))
        assert (shown.status, shown.text) == ("empty_no_coverage", UNCOVERED_TEXT)
        assert view_for(StatusView.FULL).name is StatusView.FULL
        assert view_for(StatusView.COVERAGE_BLIND).name is StatusView.COVERAGE_BLIND

    def test_step_summaries_use_the_view(self) -> None:
        empty = result("search_events", QueryStatus.EMPTY_NO_COVERAGE, text=UNCOVERED_TEXT)
        steps = [InvestigationStep(1, empty)]
        (full,) = step_summaries(steps, 300)
        (blind,) = step_summaries(steps, 300, CoverageBlindView())
        assert full["status"] == "empty_no_coverage"
        assert (blind["status"], blind["text"]) == ("empty", BLIND_EMPTY_TEXT)


class TestGateSubset:
    def _steps(self) -> list[InvestigationStep]:
        empty = result("search_events", QueryStatus.EMPTY_NO_COVERAGE, (AUTH,))
        return [InvestigationStep(1, result("logon_timeline")), InvestigationStep(2, empty)]

    def _dismiss(self) -> ParsedDecision:
        return ParsedDecision(TriageDecision.DISMISS, "ok", (1, 2), (1,))

    def test_default_gate_enforces_all_four(self) -> None:
        gate = EvidenceSufficiencyGate(checklist())
        assert gate.enforced == tuple(GateRequirement)
        unmet = gate.evaluate(ALERT, self._steps(), self._dismiss()).unmet
        assert unmet == (GateRequirement.COVERAGE_VERIFIED, GateRequirement.EMPTY_RESULTS_COVERED)

    def test_subset_skips_the_other_requirements_in_enum_order(self) -> None:
        wanted = [GateRequirement.CHECKLIST_SATISFIED, GateRequirement.POSITIVE_BENIGN_EVIDENCE]
        gate = EvidenceSufficiencyGate(checklist(), wanted)
        assert gate.enforced == tuple(reversed(wanted))
        verdict = gate.evaluate(ALERT, self._steps(), self._dismiss())
        assert verdict.passed
        assert verdict.messages == ()

    def test_missing_tools_per_requirement(self) -> None:
        needs = missing_tools(GateRequirement, ["related_alerts"], checklist())
        assert needs == {
            GateRequirement.COVERAGE_VERIFIED: ["check_coverage"],
            GateRequirement.POSITIVE_BENIGN_EVIDENCE: [
                "one of ['enrich_entity', 'logon_timeline', 'search_events']"
            ],
            GateRequirement.CHECKLIST_SATISFIED: ["logon_timeline", "search_events"],
        }
        assert missing_tools(GateRequirement, ALL_TOOLS, checklist()) == {}
        check_gate_feasible("x", GateRequirement, ALL_TOOLS, checklist())
        with pytest.raises(ConfigurationError, match="coverage_verified needs check_coverage"):
            check_gate_feasible("x", GateRequirement, WITHOUT_COVERAGE, checklist())

    def test_view_conflicts_and_system_template(self) -> None:
        blind = StatusView.COVERAGE_BLIND
        assert view_conflicts(StatusView.FULL, GateRequirement) == []
        assert view_conflicts(blind, GateRequirement) == [
            GateRequirement.COVERAGE_VERIFIED,
            GateRequirement.EMPTY_RESULTS_COVERED,
        ]
        assert system_template(blind, "react/system") == COVERAGE_BLIND_SYSTEM
        assert system_template(blind, "direct/system") == "direct/system"
        assert system_template(StatusView.FULL, "react/system") == "react/system"


class TestNegativeEvidenceRuleOff:
    def test_react_default_records_its_settings(self) -> None:
        h = build("react", ["done", decision("escalate", "x")])
        h.run()
        assert _decision_data(h)["ablation"] == {
            "status_view": "full",
            "tools": ALL_TOOLS,
            "max_steps": 8,
        }

    def test_direct_prompt_records_no_ablation(self) -> None:
        h = build("direct_prompt", [decision("escalate", "x")])
        h.run()
        assert "ablation" not in _decision_data(h)

    def test_react_coverage_blind_hides_the_distinction(self) -> None:
        h = build(
            "react",
            [call("search_events"), "done", decision("escalate", "x")],
            {"status_view": "coverage_blind"},
            tools=_uncovered_tools(),
        )
        h.run()
        system = h.model.requests[0].messages[0].content
        assert "empty_no_coverage" not in system
        assert "check_coverage" not in system
        tool_message = h.model.requests[1].messages[-1]
        assert tool_message.role is Role.TOOL
        assert "[step 1] search_events -> empty rows=0" in tool_message.content
        assert "coverage" not in tool_message.content.lower()
        assert BLIND_EMPTY_TEXT in tool_message.content
        data = _decision_data(h)
        assert "react/system_coverage_blind@v2" in str(data["templates"])
        assert data["ablation"] == {
            "status_view": "coverage_blind",
            "tools": ALL_TOOLS,
            "max_steps": 8,
        }
        (tool_entry,) = h.entries(EntryKind.TOOL_CALL)
        assert tool_entry.status == "empty_no_coverage"

    def test_full_rule_blocks_the_uncovered_dismissal(self) -> None:
        script = [*UNCOVERED_SCRIPT, "x", decision("escalate", "y")]
        h = build("evidence_sufficient", script, tools=_uncovered_tools())
        outcome = h.run()
        assert outcome.decision is TriageDecision.ESCALATE
        first = h.entries(EntryKind.GATE)[0]
        assert first.data["enforced"] == tuple(str(r) for r in GateRequirement)
        assert first.data["unmet"] == ("coverage_verified", "empty_results_covered")

    def test_rule_off_lets_the_uncovered_dismissal_pass(self) -> None:
        h = build("evidence_sufficient", UNCOVERED_SCRIPT, RULE_OFF, tools=_uncovered_tools())
        outcome = h.run()
        assert outcome.decision is TriageDecision.DISMISS
        assert not outcome.forced
        (gate,) = h.entries(EntryKind.GATE)
        assert gate.data["enforced"] == tuple(NO_RULE)
        assert "empty_no_coverage" not in _shown(h)
        ablation = _decision_data(h)["ablation"]
        assert isinstance(ablation, Mapping)
        assert ablation["status_view"] == "coverage_blind"
        assert ablation["gate_requirements"] == tuple(NO_RULE)
        assert ablation["review"] == "none"
        assert ablation["extra_round_steps"] == 4

    def test_gate_only_ablation_keeps_the_full_view(self) -> None:
        params = {"gate_requirements": NO_RULE}
        h = build("evidence_sufficient", UNCOVERED_SCRIPT, params, tools=_uncovered_tools())
        assert h.run().decision is TriageDecision.DISMISS
        assert "empty_no_coverage" in _shown(h)

    def test_blind_challenger_sees_the_blind_statuses(self) -> None:
        params = {**RULE_OFF, "review": "challenger"}
        script = [*UNCOVERED_SCRIPT, _challenge("dismiss", "benign")]
        h = build("evidence_sufficient", script, params, tools=_uncovered_tools())
        assert h.run().decision is TriageDecision.DISMISS
        shown = _shown(h)
        assert "[step 2] search_events" in shown
        assert "-> empty rows=0" in shown
        assert "empty_no_coverage" not in shown


class TestCoverageToolRemoved:
    def test_react_without_check_coverage(self) -> None:
        h = build("react", ["done", decision("escalate", "x")], {"tools": WITHOUT_COVERAGE})
        h.run()
        assert "check_coverage" not in [spec.name for spec in h.model.requests[0].tools]

    def test_gate_must_not_demand_coverage_without_the_tool(self) -> None:
        with pytest.raises(ConfigurationError, match="coverage_verified needs check_coverage"):
            build("evidence_sufficient", [], {"tools": WITHOUT_COVERAGE})

    def test_explicit_requirements_without_coverage_build(self) -> None:
        params = {
            "tools": WITHOUT_COVERAGE,
            "gate_requirements": [
                "positive_benign_evidence",
                "empty_results_covered",
                "checklist_satisfied",
            ],
        }
        script: list[Step] = [
            call("logon_timeline"),
            THOUGHT,
            decision("dismiss", RATIONALE, evidence=[1], benign=[1]),
        ]
        h = build("evidence_sufficient", script, params)
        assert h.run().decision is TriageDecision.DISMISS
        ablation = _decision_data(h)["ablation"]
        assert isinstance(ablation, Mapping)
        assert ablation["tools"] == tuple(WITHOUT_COVERAGE)

    @pytest.mark.parametrize(
        ("params", "message"),
        [
            ({"tools": ["related_alerts", "check_coverage"]}, "positive_benign_evidence needs"),
            (
                {"tools": ["enrich_entity", "check_coverage"]},
                "checklist_satisfied needs logon_timeline, search_events",
            ),
        ],
    )
    def test_other_infeasible_requirements(self, params: dict[str, object], message: str) -> None:
        with pytest.raises(ConfigurationError, match=message):
            build("evidence_sufficient", [], params)


class TestParameterValidation:
    @pytest.mark.parametrize(
        ("params", "message"),
        [
            ({"status_view": "coverage_blind"}, "must not enforce"),
            (
                {"status_view": "coverage_blind", "gate_requirements": ["empty_results_covered"]},
                "must not enforce",
            ),
            ({"challenger": True, "review": "same_context"}, "contradicts review"),
            ({"challenger": True, "review": "none"}, "contradicts review"),
            ({"max_steps": 3}, "must not exceed max_steps"),
            ({"gate_requirements": []}, "at least one requirement"),
            ({"gate_requirements": ["vibes"]}, "invalid parameters"),
            ({"review": "panel"}, "invalid parameters"),
        ],
    )
    def test_invalid_evidence_params(self, params: dict[str, object], message: str) -> None:
        with pytest.raises(ConfigurationError, match=message):
            build("evidence_sufficient", [], params)

    def test_react_rejects_gate_params(self) -> None:
        with pytest.raises(ConfigurationError, match="invalid parameters"):
            build("react", [], {"gate_requirements": NO_RULE})

    def test_budget_variant_with_scaled_extra_round(self) -> None:
        h = build("evidence_sufficient", [], {"max_steps": 4, "extra_round_steps": 2})
        h.run()
        ablation = _decision_data(h)["ablation"]
        assert isinstance(ablation, Mapping)
        assert (ablation["max_steps"], ablation["extra_round_steps"]) == (4, 2)

    def test_review_challenger_equals_challenger_true(self) -> None:
        h = build(
            "evidence_sufficient",
            [*GOOD_SCRIPT, _challenge("dismiss")],
            {"review": "challenger", "challenger": True},
        )
        assert h.run().decision is TriageDecision.DISMISS
        assert [m.role for m in h.model.requests[-1].messages] == [Role.SYSTEM, Role.USER]
        ablation = _decision_data(h)["ablation"]
        assert isinstance(ablation, Mapping)
        assert ablation["review"] == "challenger"


class TestSameContextReview:
    def test_reviews_in_the_investigating_conversation(self) -> None:
        h = build(
            "evidence_sufficient",
            [*GOOD_SCRIPT, _challenge("dismiss", "benign: known key")],
            {"review": "same_context"},
        )
        outcome = h.run()
        assert outcome.decision is TriageDecision.DISMISS
        assert not outcome.forced
        request = h.model.requests[-1]
        assert request.tools == ()
        assert request.response_schema is not None
        assert "verdict" in json.dumps(request.response_schema)
        shown = _shown(h)
        assert THOUGHT in shown
        assert RATIONALE in shown
        assert "review it as a skeptical security reviewer" in request.messages[-1].content
        (challenge,) = h.entries(EntryKind.CHALLENGE)
        assert challenge.data["reviewer"] == "same_context"
        assert challenge.data["template"] == "review/same_context@v1"
        assert challenge.data["overrode"] is False
        assert challenge.data["phase"] == "review"
        data = _decision_data(h)
        assert data["challenger_verdict"] == "dismiss"
        assert "review/same_context@v1" in str(data["templates"])

    def test_disagreement_forces_escalation(self) -> None:
        h = build(
            "evidence_sufficient",
            [*GOOD_SCRIPT, _challenge("escalate", "key may be stolen")],
            {"review": "same_context"},
        )
        outcome = h.run()
        assert outcome.forced
        assert outcome.decision is TriageDecision.ESCALATE
        assert outcome.forced_cause is ForcedCause.CHALLENGER
        assert "same-context review disagreed" in outcome.forced_reason
        assert "key may be stolen" in outcome.forced_reason
        assert outcome.gate is not None
        assert outcome.gate.passed
        assert h.entries(EntryKind.CHALLENGE)[0].data["overrode"] is True
        assert _decision_data(h)["challenger_verdict"] == "escalate"

    def test_invalid_reply_escalates_with_parse_cause(self) -> None:
        h = build(
            "evidence_sufficient", [*GOOD_SCRIPT, "nope", "still nope"], {"review": "same_context"}
        )
        outcome = h.run()
        assert outcome.forced
        assert outcome.forced_cause is ForcedCause.PARSE
        assert "same-context review reply invalid" in outcome.forced_reason
        assert h.entries(EntryKind.CHALLENGE)[0].data["valid"] is False

    def test_review_temperature_and_no_review_of_escalations(self) -> None:
        h = build(
            "evidence_sufficient",
            [*GOOD_SCRIPT, _challenge("dismiss")],
            {"review": "same_context", "challenger_temperature": 0.4},
        )
        h.run()
        assert h.model.requests[-1].params.temperature == 0.4
        h = build(
            "evidence_sufficient", ["x", decision("escalate", "bad")], {"review": "same_context"}
        )
        h.run()
        assert h.entries(EntryKind.CHALLENGE) == []

    def test_review_none_disables_the_challenger_default(self) -> None:
        h = build("evidence_sufficient", GOOD_SCRIPT, {"review": "none"})
        assert h.run().decision is TriageDecision.DISMISS
        assert h.entries(EntryKind.CHALLENGE) == []
