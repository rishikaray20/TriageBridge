"""Published LLM baselines: direct prompt, ReAct, self-consistency, Self-Refine, CoVe.

Our reading of each paper and its adaptation to alert triage is in docs/agent_design.md.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import replace

from triagebench.application.strategies.base import (
    Collaborators,
    LlmTriageStrategy,
    StrategySettings,
    verdict_of,
)
from triagebench.application.strategies.protocol import ParsedDecision
from triagebench.application.strategies.session import (
    DecisionParseError,
    TriageSession,
    Verdict,
)
from triagebench.domain.errors import InvariantViolationError
from triagebench.domain.llm import ChatMessage
from triagebench.domain.triage import ForcedCause, TriageDecision
from triagebench.ports.prompts import RenderedPrompt


class DirectPromptStrategy(LlmTriageStrategy):
    """The alert only, no tools, one structured decision."""

    def _decide(self, session: TriageSession, system: RenderedPrompt) -> Verdict:
        session.phase = "decide"
        reply = self._parts.decider.decide(
            session,
            self._opening(session, system),
            self._settings.params,
            variables={"stop_reason": "no_tools"},
        )
        return verdict_of(reply.value)


class ReactStrategy(LlmTriageStrategy):
    """Think-act-observe with native tool calls under a step budget (Yao et al. 2022)."""

    def _decide(self, session: TriageSession, system: RenderedPrompt) -> Verdict:
        return verdict_of(self._react(session, system).value)


class SelfConsistencyStrategy(LlmTriageStrategy):
    """N independent ReAct runs with fixed seeds; majority vote; a tie escalates (forced).

    Samples whose decision cannot be parsed abstain (Wang et al. 2022 aggregate parsed
    answers only). The score is the share of ESCALATE votes among valid votes.
    """

    def __init__(
        self, settings: StrategySettings, parts: Collaborators, seeds: tuple[int, ...]
    ) -> None:
        """Run one sample per seed (temperature comes from `settings.params`)."""
        super().__init__(settings, parts)
        if not seeds:
            raise InvariantViolationError("self-consistency needs at least one seed")
        self._seeds = seeds

    def _decide(self, session: TriageSession, system: RenderedPrompt) -> Verdict:
        votes: list[ParsedDecision] = []
        for index, seed in enumerate(self._seeds):
            session.start_sample(index)
            params = self._settings.params.with_seed(seed)
            try:
                votes.append(self._react(session, system, params).value)
            except DecisionParseError:
                continue
        session.sample = None
        return _majority(votes, len(self._seeds))


def _majority(votes: list[ParsedDecision], samples: int) -> Verdict:
    counts = Counter(vote.decision for vote in votes)
    escalate, dismiss = counts[TriageDecision.ESCALATE], counts[TriageDecision.DISMISS]
    details: dict[str, object] = {
        "votes": [str(v.decision) for v in votes],
        "samples": samples,
        "valid_votes": len(votes),
    }
    summary = f"{escalate} escalate / {dismiss} dismiss of {len(votes)} valid votes"
    if not votes:
        reason = f"self-consistency: no valid sample decision ({samples} samples)"
        return replace(Verdict.forced(reason, ForcedCause.NO_VALID_VOTE), details=details)
    score = escalate / len(votes)
    if escalate == dismiss:
        reason = f"self-consistency tie: {summary}"
        verdict = Verdict.forced(reason, ForcedCause.TIE)
        return replace(verdict, score=score, details=details)
    winner = TriageDecision.ESCALATE if escalate > dismiss else TriageDecision.DISMISS
    chosen = next(vote for vote in votes if vote.decision is winner)
    rationale = f"Majority {summary}. {chosen.rationale}"
    return Verdict(winner, rationale, score=score, details=details)


class SelfRefineStrategy(LlmTriageStrategy):
    """ReAct, then feedback and a revised decision in the SAME context (Madaan et al. 2023)."""

    def __init__(self, settings: StrategySettings, parts: Collaborators, rounds: int) -> None:
        """Run `rounds` feedback-and-refine iterations (at least one)."""
        super().__init__(settings, parts)
        self._rounds = max(1, rounds)

    def _decide(self, session: TriageSession, system: RenderedPrompt) -> Verdict:
        reply = self._react(session, system)
        params = self._settings.params
        for index in range(self._rounds):
            session.phase = f"feedback_{index + 1}"
            ask = self._render(session, "self_refine/feedback", {"round": index + 1})
            history = [*reply.messages, ChatMessage.user(ask)]
            feedback = session.complete(history, params)
            history.append(feedback.as_message())
            session.phase = f"refine_{index + 1}"
            reply = self._parts.decider.decide(session, history, params, "self_refine/refine")
        return verdict_of(reply.value)


class CoveStrategy(LlmTriageStrategy):
    """Draft decision, verification questions and answers in the same context, final decision.

    Chain-of-Verification (Dhuliawala et al. 2023) in its joint/two-step form: the
    verification answers condition on the draft and the investigation transcript.
    """

    def __init__(self, settings: StrategySettings, parts: Collaborators, questions: int) -> None:
        """Ask for at most `questions` verification questions."""
        super().__init__(settings, parts)
        self._questions = max(1, questions)

    def _decide(self, session: TriageSession, system: RenderedPrompt) -> Verdict:
        params = self._settings.params
        draft = self._react(session, system)
        session.phase = "verify_plan"
        plan = self._render(session, "cove/plan", {"questions": self._questions})
        history = [*draft.messages, ChatMessage.user(plan)]
        history.append(session.complete(history, params).as_message())
        session.phase = "verify_answer"
        history.append(ChatMessage.user(self._render(session, "cove/answer", {})))
        history.append(session.complete(history, params).as_message())
        session.phase = "final"
        final = self._parts.decider.decide(session, history, params, "cove/final")
        return verdict_of(final.value)
