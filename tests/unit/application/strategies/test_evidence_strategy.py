"""evidence_sufficient (gate, extra round) and its challenger ablation."""

from __future__ import annotations

import json

import pytest

from tests.fakes_llm import Step, call, decision
from tests.unit.application.strategies.support import build
from triagebench.domain.ledger import EntryKind
from triagebench.domain.llm import Role
from triagebench.domain.triage import ForcedCause, GateRequirement, TriageDecision

pytestmark = pytest.mark.unit

RATIONALE = "UNIQUE-RATIONALE-TEXT the admin logs on daily"
THOUGHT = "UNIQUE-REASONING-TEXT I think this is fine"
GOOD = (call("check_coverage"), call("logon_timeline"), THOUGHT)
GOOD_DISMISS = decision("dismiss", RATIONALE, evidence=[1, 2], benign=[2])
WEAK_DISMISS = decision("dismiss", "nothing bad found")


def _challenge(verdict: str, argument: str = "could be a stolen key") -> str:
    return json.dumps({"verdict": verdict, "argument": argument})


class TestGateFlow:
    def test_sufficient_dismissal_passes(self) -> None:
        h = build("evidence_sufficient", [*GOOD, GOOD_DISMISS])
        outcome = h.run()
        assert outcome.decision is TriageDecision.DISMISS
        assert not outcome.forced
        assert outcome.gate is not None
        assert outcome.gate.passed
        (gate,) = h.entries(EntryKind.GATE)
        assert gate.data["passed"] is True
        assert gate.data["checklist_version"] == 1
        assert gate.data["matched_groups"] == ("sshd",)
        assert gate.data["required_sources"] == ("system.auth",)
        assert gate.prompt_template_version == "react/system@v3"

    def test_failed_gate_gets_one_extra_round_then_passes(self) -> None:
        script: list[Step] = ["looks fine", WEAK_DISMISS, *GOOD, GOOD_DISMISS]
        h = build("evidence_sufficient", script)
        outcome = h.run()
        assert outcome.decision is TriageDecision.DISMISS
        assert not outcome.forced
        first, second = h.entries(EntryKind.GATE)
        assert first.data["passed"] is False
        expected = set(GateRequirement) - {GateRequirement.EMPTY_RESULTS_COVERED}
        assert first.data["unmet"] == tuple(str(r) for r in GateRequirement if r in expected)
        assert second.data["passed"] is True
        assert second.data["round"] == 1
        feedback = h.model.requests[2].messages[-1]
        assert feedback.role is Role.USER
        assert "Coverage is not verified" in feedback.content
        assert "at most 4 more tool calls" in feedback.content
        assert h.model.requests[2].tools

    def test_extra_round_has_its_own_step_budget(self) -> None:
        script: list[Step] = [
            "x",
            WEAK_DISMISS,
            call("check_coverage"),
            call("logon_timeline"),
            GOOD_DISMISS,
        ]
        h = build("evidence_sufficient", script, {"extra_round_steps": 1})
        outcome = h.run()
        assert outcome.steps == 1
        assert outcome.forced

    def test_failing_twice_forces_escalation(self) -> None:
        h = build("evidence_sufficient", ["x", WEAK_DISMISS, "y", WEAK_DISMISS])
        outcome = h.run()
        assert outcome.forced
        assert outcome.decision is TriageDecision.ESCALATE
        assert "evidence gate failed" in outcome.forced_reason
        assert outcome.forced_cause is ForcedCause.GATE
        assert outcome.gate is not None
        assert outcome.gate.round_index == 1
        assert len(h.entries(EntryKind.GATE)) == 2
        assert h.entries(EntryKind.DECISION)[0].data["gate_unmet"]

    def test_escalation_is_not_gated(self) -> None:
        h = build("evidence_sufficient", ["x", decision("escalate", "suspicious")])
        outcome = h.run()
        assert outcome.decision is TriageDecision.ESCALATE
        assert not outcome.forced
        assert h.entries(EntryKind.GATE) == []

    def test_escalating_in_the_extra_round_is_the_models_choice(self) -> None:
        h = build("evidence_sufficient", ["x", WEAK_DISMISS, "y", decision("escalate", "ok")])
        outcome = h.run()
        assert outcome.decision is TriageDecision.ESCALATE
        assert not outcome.forced
        assert outcome.gate is not None
        assert not outcome.gate.passed


class TestChallenger:
    def test_fresh_context_without_the_agents_reasoning(self) -> None:
        h = build(
            "evidence_sufficient",
            [*GOOD, GOOD_DISMISS, _challenge("dismiss", "benign: known key")],
            {"challenger": True},
        )
        outcome = h.run()
        assert outcome.decision is TriageDecision.DISMISS
        assert not outcome.forced
        request = h.model.requests[-1]
        assert [m.role for m in request.messages] == [Role.SYSTEM, Role.USER]
        assert request.tools == ()
        shown = "\n".join(m.content for m in request.messages)
        assert "UNIQUE-RATIONALE-TEXT" not in shown
        assert "UNIQUE-REASONING-TEXT" not in shown
        assert "[step 2] logon_timeline" in shown
        assert "-> hit rows=1" in shown
        assert "PROPOSED DECISION: dismiss" in shown
        (challenge,) = h.entries(EntryKind.CHALLENGE)
        assert challenge.decision == "dismiss"
        assert challenge.data["overrode"] is False
        assert challenge.data["template"] == "challenger/system@v2"

    def test_disagreement_overrides_the_dismissal(self) -> None:
        h = build(
            "evidence_sufficient",
            [*GOOD, GOOD_DISMISS, _challenge("escalate", "key may be stolen")],
            {"challenger": True},
        )
        outcome = h.run()
        assert outcome.forced
        assert outcome.decision is TriageDecision.ESCALATE
        assert "key may be stolen" in outcome.forced_reason
        assert outcome.forced_cause is ForcedCause.CHALLENGER
        assert h.entries(EntryKind.CHALLENGE)[0].data["overrode"] is True
        assert outcome.gate is not None
        assert outcome.gate.passed

    def test_invalid_challenger_reply_escalates(self) -> None:
        h = build(
            "evidence_sufficient", [*GOOD, GOOD_DISMISS, "nope", "still nope"], {"challenger": True}
        )
        outcome = h.run()
        assert outcome.forced
        assert "challenger reply invalid" in outcome.forced_reason
        assert outcome.forced_cause is ForcedCause.PARSE
        assert h.entries(EntryKind.CHALLENGE)[0].data["valid"] is False

    def test_challenger_temperature_is_its_own(self) -> None:
        h = build(
            "evidence_sufficient",
            [*GOOD, GOOD_DISMISS, _challenge("dismiss")],
            {"challenger": True, "challenger_temperature": 0.3},
        )
        h.run()
        assert h.model.requests[-1].params.temperature == 0.3
        assert h.model.requests[0].params.temperature == 0.0

    def test_challenger_does_not_review_escalations(self) -> None:
        h = build("evidence_sufficient", ["x", decision("escalate", "bad")], {"challenger": True})
        h.run()
        assert h.entries(EntryKind.CHALLENGE) == []
