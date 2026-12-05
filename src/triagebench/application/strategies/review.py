"""Reviewers of a gated DISMISS: the common interface and the same-context reviewer.

`Challenger` (`evidence.py`, ADR 0015) reviews in a fresh context that sees only the alert
and a structured evidence summary. `SameContextReviewer` is its ablation: the investigating
conversation itself is asked to review its own dismissal (template `review/same_context`),
with the same reply schema (`{"verdict", "argument"}`) and the same consequences: a
disagreement is a forced ESCALATE with `ForcedCause.CHALLENGER`, and an invalid reply
(after one repair) a forced ESCALATE with `ForcedCause.PARSE`. Each review is a CHALLENGE
ledger entry whose `reviewer` field tells the two apart.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from enum import StrEnum
from typing import Protocol

from triagebench.application.strategies.decide import DecisionRequester
from triagebench.application.strategies.prompting import render
from triagebench.application.strategies.session import (
    DecisionParseError,
    ForcedEscalation,
    TriageSession,
    Verdict,
)
from triagebench.domain.ledger import EntryKind
from triagebench.domain.llm import ChatMessage, GenerationParams
from triagebench.domain.triage import ForcedCause
from triagebench.ports.prompts import PromptRenderer

SAME_CONTEXT_REVIEW = "review/same_context"


class ReviewMode(StrEnum):
    """Configured review of a gated DISMISS (strategy param `review`)."""

    NONE = "none"
    CHALLENGER = "challenger"
    SAME_CONTEXT = "same_context"


class DismissalReviewer(Protocol):
    """Reviews a DISMISS that passed the gate; may turn it into a forced ESCALATE."""

    def review(
        self,
        session: TriageSession,
        proposal: Verdict,
        conversation: Sequence[ChatMessage] = (),
    ) -> Verdict:
        """Return `proposal` (with review details) if the reviewer agrees, else a forced ESCALATE.

        `conversation` is the investigating agent's conversation up to its decision; a
        fresh-context reviewer must ignore it.

        Raises:
            ForcedEscalation: If the reviewer's reply is invalid twice.
        """
        ...


def reviewed(proposal: Verdict, verdict: str, argument: str, reviewer: str) -> Verdict:
    """The outcome of a valid review: the proposal if `verdict` is dismiss, else escalate."""
    details = {**proposal.details, "challenger_verdict": verdict}
    if verdict == "dismiss":
        return replace(proposal, details=details)
    reason = f"{reviewer} disagreed with the dismissal: {argument}"
    forced = Verdict.forced(reason, ForcedCause.CHALLENGER, proposal.gate)
    return replace(forced, details=details)


class SameContextReviewer:
    """Asks the investigating conversation to review its own dismissal."""

    def __init__(
        self, renderer: PromptRenderer, decider: DecisionRequester, params: GenerationParams
    ) -> None:
        """Compose the reviewer from the shared renderer and decision requester."""
        self._renderer = renderer
        self._decider = decider
        self._params = params

    def review(
        self,
        session: TriageSession,
        proposal: Verdict,
        conversation: Sequence[ChatMessage] = (),
    ) -> Verdict:
        """Append the review request to `conversation` and apply the verdict.

        Raises:
            ForcedEscalation: If the review reply is invalid twice.
        """
        session.phase = "review"
        prompt = render(session, self._renderer, SAME_CONTEXT_REVIEW, {})
        messages = [*conversation, ChatMessage.user(prompt)]
        try:
            reply = self._decider.challenge(session, messages, self._params)
        except DecisionParseError as exc:
            self._record(session, verdict="", argument="", valid=False)
            msg = f"same-context review reply invalid: {exc.reason}"
            raise ForcedEscalation(msg, ForcedCause.PARSE) from exc
        verdict, argument = reply.value.verdict, reply.value.argument
        self._record(session, verdict=verdict, argument=argument, valid=True)
        return reviewed(proposal, verdict, argument, "same-context review")

    def _record(self, session: TriageSession, *, verdict: str, argument: str, valid: bool) -> None:
        session.record(
            EntryKind.CHALLENGE,
            {
                "valid": valid,
                "overrode": valid and verdict != "dismiss",
                "reviewer": str(ReviewMode.SAME_CONTEXT),
                "steps_shown": [step.number for step in session.steps],
                "template": self._renderer.render(SAME_CONTEXT_REVIEW, {}).template_version,
            },
            decision=verdict,
            rationale=argument,
        )
