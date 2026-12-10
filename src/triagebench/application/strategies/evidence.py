"""Our method: ReAct plus the deterministic evidence-sufficiency gate, optionally challenged.

A DISMISS must pass `EvidenceSufficiencyGate` (ADR 0014). If it fails, the agent gets ONE
more investigation round with the unmet requirements listed; if it still fails, the decision
is a forced ESCALATE. ESCALATE decisions are not gated. With a `Challenger`, a gated DISMISS
is reviewed in a fresh context that sees only the alert and a structured evidence summary
(ADR 0015); if the challenger disagrees, the decision is a forced ESCALATE. Any
`DismissalReviewer` can take the challenger's place (the same-context review ablation).
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass, replace

from triagebench.application.strategies.alert_view import alert_variables
from triagebench.application.strategies.base import (
    Collaborators,
    LlmTriageStrategy,
    StrategySettings,
    verdict_of,
)
from triagebench.application.strategies.decide import DecisionRequester, Reply
from triagebench.application.strategies.gate import EvidenceSufficiencyGate
from triagebench.application.strategies.prompting import render
from triagebench.application.strategies.protocol import ParsedDecision
from triagebench.application.strategies.review import DismissalReviewer
from triagebench.application.strategies.session import (
    DecisionParseError,
    ForcedEscalation,
    TriageSession,
    Verdict,
)
from triagebench.application.strategies.steps import InvestigationStep
from triagebench.application.strategies.untrusted import FIELD_TOKENS, TOOL_TOKENS, neutralize
from triagebench.application.strategies.views import FULL_VIEW, ResultView
from triagebench.domain.frozen import thaw
from triagebench.domain.ledger import EntryKind
from triagebench.domain.llm import ChatMessage, GenerationParams
from triagebench.domain.triage import ForcedCause, GateResult, TriageDecision
from triagebench.ports.prompts import PromptRenderer, RenderedPrompt

CHALLENGER_SYSTEM = "challenger/system"


def _arguments(step: InvestigationStep) -> str:
    text = json.dumps(thaw(step.arguments), sort_keys=True, default=str)
    return neutralize(text, FIELD_TOKENS)


def step_summaries(
    steps: list[InvestigationStep], max_chars: int, view: ResultView = FULL_VIEW
) -> list[dict[str, object]]:
    """Structured evidence: tool, arguments, status, rows and compact result text only.

    Never includes the investigating agent's messages, reasoning or rationale. Statuses and
    texts are shown through `view` (the same view the investigating agent had).
    """
    summaries: list[dict[str, object]] = []
    for step in steps:
        shown = view.show(step.result)
        text = " ".join(neutralize(shown.text, TOOL_TOKENS).split())
        if len(text) > max_chars:
            text = text[: max_chars - 3] + "..."
        summaries.append(
            {
                "step": step.number,
                "tool": step.tool,
                "arguments": _arguments(step),
                "status": shown.status,
                "row_count": step.result.row_count,
                "text": text,
            }
        )
    return summaries


@dataclass(frozen=True, slots=True)
class ChallengerSettings:
    """Sampling and evidence-summary size for the challenger."""

    params: GenerationParams
    summary_chars: int = 300
    view: ResultView = FULL_VIEW


class Challenger:
    """Argues the attack hypothesis against a proposed DISMISS in a fresh context."""

    def __init__(
        self, renderer: PromptRenderer, decider: DecisionRequester, settings: ChallengerSettings
    ) -> None:
        """Compose the challenger from the shared renderer and decision requester."""
        self._renderer = renderer
        self._decider = decider
        self._settings = settings

    def review(
        self,
        session: TriageSession,
        proposal: Verdict,
        conversation: Sequence[ChatMessage] = (),  # noqa: ARG002 - fresh context by design
    ) -> Verdict:
        """Return `proposal` if the challenger agrees, else a forced ESCALATE.

        The investigating `conversation` is ignored: the challenger sees only the alert and
        the evidence summary (ADR 0015).

        Raises:
            ForcedEscalation: If the challenger's reply is invalid twice.
        """
        session.phase = "challenge"
        messages = self._messages(session)
        try:
            reply = self._decider.challenge(session, messages, self._settings.params)
        except DecisionParseError as exc:
            self._record(session, verdict="", argument="", valid=False)
            msg = f"challenger reply invalid: {exc.reason}"
            raise ForcedEscalation(msg, ForcedCause.PARSE) from exc
        verdict, argument = reply.value.verdict, reply.value.argument
        self._record(session, verdict=verdict, argument=argument, valid=True)
        details = {**proposal.details, "challenger_verdict": verdict}
        if verdict == "dismiss":
            return replace(proposal, details=details)
        reason = f"challenger disagreed with the dismissal: {argument}"
        forced = Verdict.forced(reason, ForcedCause.CHALLENGER, proposal.gate)
        return replace(forced, details=details)

    def _messages(self, session: TriageSession) -> list[ChatMessage]:
        system = render(session, self._renderer, CHALLENGER_SYSTEM, {})
        variables = {
            **alert_variables(session.alert),
            "steps": step_summaries(
                session.steps, self._settings.summary_chars, self._settings.view
            ),
            "proposed_decision": str(TriageDecision.DISMISS),
        }
        evidence = render(session, self._renderer, "challenger/evidence", variables)
        return [ChatMessage.system(system), ChatMessage.user(evidence)]

    def _record(self, session: TriageSession, *, verdict: str, argument: str, valid: bool) -> None:
        session.record(
            EntryKind.CHALLENGE,
            {
                "valid": valid,
                "overrode": valid and verdict != "dismiss",
                "steps_shown": [step.number for step in session.steps],
                "template": self._renderer.render(CHALLENGER_SYSTEM, {}).template_version,
            },
            decision=verdict,
            rationale=argument,
        )


class EvidenceSufficientStrategy(LlmTriageStrategy):
    """ReAct whose DISMISS must pass the evidence-sufficiency gate (one extra round)."""

    def __init__(
        self,
        settings: StrategySettings,
        parts: Collaborators,
        gate: EvidenceSufficiencyGate,
        extra_round_steps: int,
        challenger: DismissalReviewer | None = None,
    ) -> None:
        """Gate with `gate`; the extra round may run `extra_round_steps` tool calls.

        `challenger` reviews every gated DISMISS (a `Challenger` or another
        `DismissalReviewer`, e.g. `SameContextReviewer`); `None` disables the review.
        """
        super().__init__(settings, parts)
        self._gate = gate
        self._extra_steps = max(1, extra_round_steps)
        self._challenger = challenger

    def _decide(self, session: TriageSession, system: RenderedPrompt) -> Verdict:
        reply = self._react(session, system)
        for round_index in (0, 1):
            parsed = reply.value
            if parsed.decision is TriageDecision.ESCALATE:
                return verdict_of(parsed, session.last_gate)
            result = self._evaluate(session, parsed, round_index)
            if result.passed:
                return self._challenge(session, verdict_of(parsed, result), reply.messages)
            if round_index == 1:
                break
            reply = self._extra_round(session, reply, result)
        reason = "evidence gate failed after the extra investigation round"
        return Verdict.forced(reason, ForcedCause.GATE, session.last_gate)

    def _evaluate(
        self, session: TriageSession, parsed: ParsedDecision, round_index: int
    ) -> GateResult:
        result = self._gate.evaluate(session.alert, session.steps, parsed, round_index)
        session.last_gate = result
        required = self._gate.requirements(session.alert)
        session.record(
            EntryKind.GATE,
            {
                "round": round_index,
                "passed": result.passed,
                "unmet": [str(r) for r in result.unmet],
                "messages": list(result.messages),
                "checklist_version": self._gate.checklist_version,
                "enforced": [str(r) for r in self._gate.enforced],
                "matched_groups": list(required.matched_groups),
                "required_sources": [str(s) for s in required.sources],
                "required_checks": [c.describe() for c in required.checks],
                "evidence_steps": list(parsed.evidence_steps),
                "benign_evidence_steps": list(parsed.benign_evidence_steps),
            },
            decision=str(parsed.decision),
            summary="passed" if result.passed else f"unmet: {', '.join(result.unmet)}",
        )
        return result

    def _extra_round(
        self, session: TriageSession, reply: Reply[ParsedDecision], result: GateResult
    ) -> Reply[ParsedDecision]:
        session.phase = "gate_round"
        feedback = self._render(
            session,
            "gate/feedback",
            {"messages": list(result.messages), "max_steps": self._extra_steps},
        )
        messages = [*reply.messages, ChatMessage.user(feedback)]
        loop = self._investigate(session, messages, max_steps=self._extra_steps)
        return self._final_decision(session, loop)

    def _challenge(
        self, session: TriageSession, proposal: Verdict, conversation: Sequence[ChatMessage]
    ) -> Verdict:
        if self._challenger is None:
            return proposal
        return self._challenger.review(session, proposal, conversation)
