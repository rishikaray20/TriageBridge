"""The LLM strategies with a scripted model, stub tools and an in-memory ledger."""

from __future__ import annotations

from typing import ClassVar

import pytest

from tests.fakes_llm import FakeReply, Step, call, decision
from tests.unit.application.strategies.support import (
    ALERT,
    ManualClock,
    StubTool,
    build,
    default_tools,
)
from triagebench.domain.errors import ConfigurationError, ExternalServiceError
from triagebench.domain.ledger import EntryKind
from triagebench.domain.llm import Role
from triagebench.domain.triage import ForcedCause, TriageDecision

pytestmark = pytest.mark.unit

DISMISS = decision("dismiss", "known admin logon", evidence=[1, 2], benign=[2])
INVESTIGATE = (call("check_coverage"), call("logon_timeline"), "enough evidence")


def _texts(messages: object) -> str:
    return "\n".join(m.content for m in messages)  # type: ignore[attr-defined]


class TestDirectPrompt:
    def test_one_structured_call_without_tools(self) -> None:
        h = build("direct_prompt", [decision("escalate", "unclear")])
        outcome = h.run()
        assert outcome.decision is TriageDecision.ESCALATE
        assert not outcome.forced
        assert len(h.model.requests) == 1
        request = h.model.requests[0]
        assert request.tools == ()
        assert request.response_schema is not None
        assert h.kinds() == [EntryKind.MODEL_TURN, EntryKind.DECISION]
        assert {e.prompt_template_version for e in h.ledger.entries} == {"direct/system@v1"}
        assert "sshd: attempt to login" in request.messages[1].content


class TestReact:
    def test_happy_path_records_steps_and_accounting(self) -> None:
        h = build("react", [*INVESTIGATE, DISMISS])
        outcome = h.run()
        assert outcome.decision is TriageDecision.DISMISS
        assert (outcome.steps, outcome.prompt_tokens, outcome.completion_tokens) == (2, 40, 20)
        assert outcome.parse_failures == 0
        assert outcome.run_id == "run-1"
        assert [e.summary for e in outcome.evidence] == [
            "[step 1] check_coverage: hit rows=1",
            "[step 2] logon_timeline: hit rows=1",
        ]
        assert h.kinds() == [
            EntryKind.MODEL_TURN,
            EntryKind.TOOL_CALL,
            EntryKind.MODEL_TURN,
            EntryKind.TOOL_CALL,
            EntryKind.MODEL_TURN,
            EntryKind.MODEL_TURN,
            EntryKind.DECISION,
        ]
        tool_entry = h.entries(EntryKind.TOOL_CALL)[0]
        assert tool_entry.data["coverage_verified"] == ("system.auth",)
        assert tool_entry.data["host"] == "web-1"
        assert tool_entry.status == "hit"
        assert {e.prompt_template_version for e in h.ledger.entries} == {"react/system@v2"}
        decision_entry = h.entries(EntryKind.DECISION)[0]
        assert decision_entry.data["evidence_steps"] == (1, 2)
        assert decision_entry.data["forced"] is False
        assert decision_entry.data["forced_cause"] is None
        assert "common/tool_result@v2" in str(decision_entry.data["templates"])

    def test_tool_results_are_shown_with_step_numbers(self) -> None:
        h = build("react", [*INVESTIGATE, DISMISS])
        h.run()
        tool_messages = [m for m in h.model.requests[2].messages if m.role is Role.TOOL]
        assert tool_messages[0].content.startswith("[step 1] check_coverage -> hit rows=1")
        assert tool_messages[1].content.startswith("[step 2] logon_timeline -> hit")
        assert tool_messages[0].tool_call_id == "call-1"

    def test_model_turn_entries_hold_accounting_and_short_preview(self) -> None:
        long_text = "x" * 1000
        h = build("react", [FakeReply(long_text, cached=True), DISMISS])
        h.run()
        turn = h.entries(EntryKind.MODEL_TURN)[0]
        assert turn.data["cached"] is True
        assert len(str(turn.data["content_preview"])) <= 300
        assert (turn.prompt_tokens, turn.completion_tokens) == (10, 5)

    def test_parse_failure_is_repaired_once(self) -> None:
        h = build("react", ["done", "this is not json", DISMISS])
        outcome = h.run()
        assert outcome.decision is TriageDecision.DISMISS
        assert outcome.parse_failures == 1
        assert len(h.entries(EntryKind.PARSE_FAILURE)) == 1
        repair = h.model.requests[-1].messages[-1].content
        assert repair.startswith("Your reply was not valid:")

    def test_double_parse_failure_forces_escalation(self) -> None:
        h = build("react", ["done", "{bad", '{"decision": "maybe"}'])
        outcome = h.run()
        assert outcome.forced
        assert outcome.decision is TriageDecision.ESCALATE
        assert outcome.parse_failures == 2
        assert "invalid structured reply" in outcome.forced_reason
        assert outcome.forced_cause is ForcedCause.PARSE
        failures = h.entries(EntryKind.PARSE_FAILURE)
        assert [f.status for f in failures] == ["repairable", "final"]

    def test_fenced_json_and_think_blocks_are_accepted(self) -> None:
        reply = f"<think>hmm</think>```json\n{DISMISS}\n```"
        outcome = build("react", ["done", reply]).run()
        assert outcome.decision is TriageDecision.DISMISS

    def test_token_budget_exhaustion_forces_escalation(self) -> None:
        h = build("react", [call("check_coverage"), call("search_events")], {"max_tokens": 30})
        outcome = h.run()
        assert outcome.forced
        assert "token budget exhausted" in outcome.forced_reason
        assert outcome.forced_cause is ForcedCause.BUDGET
        assert len(h.model.requests) == 2

    def test_wall_budget_exhaustion_forces_escalation(self) -> None:
        clock = ManualClock(tick=400.0)
        h = build("react", [*INVESTIGATE, DISMISS], {"max_seconds": 1000}, clock=clock)
        outcome = h.run()
        assert outcome.forced
        assert "wall-time budget exhausted" in outcome.forced_reason
        assert outcome.forced_cause is ForcedCause.BUDGET

    def test_identical_consecutive_calls_stop_the_loop(self) -> None:
        same = call("search_events", query="root")
        h = build("react", [same, same, DISMISS])
        outcome = h.run()
        assert outcome.steps == 1
        statuses = [e.status for e in h.entries(EntryKind.TOOL_CALL)]
        assert statuses == ["hit", "skipped"]
        assert h.entries(EntryKind.TOOL_CALL)[1].summary == "loop_detected"
        last = h.model.requests[-1]
        assert last.tools == ()
        assert "You repeated the same tool call" in last.messages[-1].content
        assert "[not run] search_events" in _texts(last.messages)

    def test_step_budget_asks_for_decision_without_tools(self) -> None:
        script: list[Step] = [call("check_coverage"), call("search_events"), DISMISS]
        h = build("react", script, {"max_steps": 2})
        outcome = h.run()
        assert outcome.steps == 2
        last = h.model.requests[-1]
        assert last.tools == ()
        assert last.response_schema is not None
        assert "budget is used up" in last.messages[-1].content

    def test_calls_beyond_the_step_budget_in_one_turn_are_skipped(self) -> None:
        both = FakeReply(tool_calls=(call("check_coverage"), call("search_events")))
        h = build("react", [both, DISMISS], {"max_steps": 1})
        outcome = h.run()
        assert outcome.steps == 1
        assert [e.status for e in h.entries(EntryKind.TOOL_CALL)] == ["hit", "skipped"]

    def test_unknown_tool_is_an_error_step(self) -> None:
        h = build("react", [call("no_such_tool"), "stop", decision("escalate", "unsure")])
        outcome = h.run()
        assert outcome.steps == 1
        entry = h.entries(EntryKind.TOOL_CALL)[0]
        assert entry.status == "error"
        assert "unknown tool" in h.model.requests[1].messages[-1].content

    def test_invalid_arguments_are_an_error_step(self) -> None:
        h = build("react", [call("search_events", bogus=1), "stop", decision("escalate", "x")])
        h.run()
        assert h.entries(EntryKind.TOOL_CALL)[0].status == "error"

    def test_model_error_forces_escalation_and_is_recorded(self) -> None:
        h = build("react", [call("check_coverage"), ExternalServiceError("ollama down")])
        outcome = h.run()
        assert outcome.forced
        assert "model error: ollama down" in outcome.forced_reason
        assert outcome.forced_cause is ForcedCause.INFRASTRUCTURE
        assert h.entries(EntryKind.MODEL_TURN)[-1].status == "error"
        assert h.kinds()[-1] is EntryKind.DECISION

    def test_tool_subset_limits_offered_tools(self) -> None:
        h = build("react", ["done", DISMISS], {"tools": ["search_events"]})
        h.run()
        assert [t.name for t in h.model.requests[0].tools] == ["search_events"]

    def test_lone_surrogates_in_model_output_do_not_break_the_ledger(self) -> None:
        bad = "\ud800 broken"
        raw = '{"decision": "escalate", "rationale": "why ' + bad + '"}'
        h = build("react", [bad, raw])
        outcome = h.run()
        assert outcome.decision is TriageDecision.ESCALATE
        for entry in h.ledger.entries:
            assert entry.entry_hash == entry.compute_hash()
        assert "?" in h.entries(EntryKind.DECISION)[0].rationale


class TestSelfConsistency:
    PARAMS: ClassVar[dict[str, object]] = {"samples": 3, "seeds": [1, 2, 3], "temperature": 0.7}

    def test_majority_vote_with_seeds(self) -> None:
        script: list[Step] = [
            "s1", decision("dismiss"),
            "s2", decision("escalate", "odd"),
            "s3", decision("dismiss"),
        ]  # fmt: skip
        h = build("self_consistency", script, self.PARAMS)
        outcome = h.run()
        assert outcome.decision is TriageDecision.DISMISS
        assert not outcome.forced
        assert outcome.score == pytest.approx(1 / 3)
        seeds = [r.params.seed for r in h.model.requests]
        assert seeds == [1, 1, 2, 2, 3, 3]
        assert {r.params.temperature for r in h.model.requests} == {0.7}
        assert h.entries(EntryKind.DECISION)[0].data["votes"] == ("dismiss", "escalate", "dismiss")
        samples = {e.data.get("sample") for e in h.entries(EntryKind.MODEL_TURN)}
        assert samples == {0, 1, 2}

    def test_steps_restart_per_sample(self) -> None:
        script: list[Step] = [
            call("check_coverage"), "a", decision("escalate", "x", evidence=[1]),
            call("search_events"), "b", decision("escalate", "y", evidence=[1]),
            "c", decision("escalate", "z"),
        ]  # fmt: skip
        h = build("self_consistency", script, self.PARAMS)
        outcome = h.run()
        assert outcome.steps == 2
        assert [e.step for e in h.entries(EntryKind.TOOL_CALL)] == [1, 1]

    def test_tie_escalates_forced(self) -> None:
        params = {"samples": 2, "seeds": [1, 2], "temperature": 0.7}
        h = build(
            "self_consistency", ["a", decision("dismiss"), "b", decision("escalate", "x")], params
        )
        outcome = h.run()
        assert outcome.forced
        assert "tie" in outcome.forced_reason
        assert outcome.forced_cause is ForcedCause.TIE
        assert outcome.score == 0.5

    def test_unparseable_sample_abstains(self) -> None:
        script: list[Step] = [
            "a", "bad", "bad again",
            "b", decision("dismiss"),
            "c", decision("escalate", "x"),
        ]  # fmt: skip
        outcome = build("self_consistency", script, self.PARAMS).run()
        assert outcome.forced
        assert "tie" in outcome.forced_reason
        assert outcome.forced_cause is ForcedCause.TIE
        assert outcome.parse_failures == 2

    def test_no_valid_votes_escalates_forced(self) -> None:
        params = {"samples": 1, "seeds": [9]}
        outcome = build("self_consistency", ["a", "x", "y"], params).run()
        assert outcome.forced
        assert "no valid sample" in outcome.forced_reason
        assert outcome.forced_cause is ForcedCause.NO_VALID_VOTE

    def test_model_error_ends_all_samples(self) -> None:
        outcome = build("self_consistency", [ExternalServiceError("down")], self.PARAMS).run()
        assert outcome.forced
        assert "model error" in outcome.forced_reason
        assert outcome.forced_cause is ForcedCause.INFRASTRUCTURE

    def test_seed_count_must_match_samples(self) -> None:
        with pytest.raises(ConfigurationError, match="one seed per sample"):
            build("self_consistency", [], {"samples": 3, "seeds": [1]})


class TestSameContextReviews:
    def test_self_refine_reviews_in_the_same_context(self) -> None:
        script: list[Step] = [
            *INVESTIGATE,
            DISMISS,
            "step 2 is solid",
            decision("escalate", "revised"),
        ]
        h = build("self_refine", script)
        outcome = h.run()
        assert outcome.decision is TriageDecision.ESCALATE
        draft_request, feedback_request, refine_request = h.model.requests[3:6]
        draft_history = (*draft_request.messages,)
        assert feedback_request.messages[: len(draft_history)] == draft_history
        assert feedback_request.messages[len(draft_history)].content == DISMISS
        assert feedback_request.tools == ()
        assert feedback_request.response_schema is None
        assert (
            refine_request.messages[: len(feedback_request.messages)] == feedback_request.messages
        )
        assert refine_request.messages[-2].content == "step 2 is solid"
        assert refine_request.response_schema is not None

    def test_cove_verifies_in_the_same_context(self) -> None:
        script: list[Step] = [
            *INVESTIGATE,
            DISMISS,
            "1. Is the user known?",
            "1. yes, step 2",
            DISMISS,
        ]
        h = build("cove", script, {"verification_questions": 2})
        outcome = h.run()
        assert outcome.decision is TriageDecision.DISMISS
        plan, answer, final = h.model.requests[4:7]
        assert plan.messages[: len(h.model.requests[3].messages)] == h.model.requests[3].messages
        assert "at most 2 short verification questions" in plan.messages[-1].content
        assert answer.messages[: len(plan.messages)] == plan.messages
        assert final.messages[: len(answer.messages)] == answer.messages
        phases = [e.data["phase"] for e in h.entries(EntryKind.MODEL_TURN)]
        assert phases[-3:] == ["verify_plan", "verify_answer", "final"]


def test_strategy_reports_name_and_model() -> None:
    h = build("react", [])
    assert (h.strategy.name, h.strategy.model) == ("react", "fake-model")


def test_unknown_parameter_is_a_configuration_error() -> None:
    with pytest.raises(ConfigurationError, match="invalid parameters"):
        build("react", [], {"max_stepz": 3})


def test_unknown_tool_in_subset_is_a_configuration_error() -> None:
    with pytest.raises(ConfigurationError):
        build("react", [], {"tools": ["nope"]})


def test_stub_tools_receive_validated_arguments() -> None:
    tools = default_tools()
    h = build(
        "react", [call("search_events", query="root"), "x", decision("escalate", "y")], tools=tools
    )
    h.run()
    searched = next(t for t in tools if t.name == "search_events")
    assert isinstance(searched, StubTool)
    assert searched.calls[0].model_dump() == {"query": "root"}
    assert ALERT.host.name == "web-1"
