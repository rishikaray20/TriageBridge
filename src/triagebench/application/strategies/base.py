"""Template Method base for LLM triage strategies, built from shared collaborators.

`LlmTriageStrategy.triage` fixes the skeleton: render the system prompt, open a session,
run the strategy-specific `_decide` hook, turn any `ForcedEscalation` into a forced
ESCALATE, and write the DECISION entry. Behaviour comes from composition (renderer, tool
loop, decision requester, budget, ledger), not from deep inheritance: every concrete
strategy subclasses this base once.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass, field, replace

import structlog

from triagebench.application.strategies.alert_view import alert_variables
from triagebench.application.strategies.budget import Budget
from triagebench.application.strategies.decide import DecisionRequester, Reply
from triagebench.application.strategies.prompting import render
from triagebench.application.strategies.protocol import ParsedDecision
from triagebench.application.strategies.session import (
    Clocks,
    ForcedEscalation,
    SessionIdentity,
    TriageSession,
    Verdict,
)
from triagebench.application.strategies.tool_loop import LoopResult, StopReason, ToolLoopRunner
from triagebench.application.tools.registry import ToolRegistry
from triagebench.domain.alert import Alert
from triagebench.domain.errors import TriageBenchError
from triagebench.domain.frozen import freeze_mapping, thaw
from triagebench.domain.llm import ChatMessage, GenerationParams
from triagebench.domain.triage import ForcedCause, GateResult, TriageOutcome
from triagebench.ports.llm import ChatModel
from triagebench.ports.prompts import PromptRenderer, RenderedPrompt
from triagebench.ports.strategy import RunContext

_log = structlog.get_logger(component="strategy")

REACT_SYSTEM = "react/system"


@dataclass(frozen=True, slots=True)
class Collaborators:
    """Shared, stateless helpers every LLM strategy is composed of."""

    renderer: PromptRenderer
    loop: ToolLoopRunner
    decider: DecisionRequester
    clocks: Clocks


@dataclass(frozen=True, slots=True)
class StrategySettings:
    """One configured strategy instance: name, model, tools, sampling and budget.

    `ablation` (JSON, frozen on construction) names the ablation settings in effect; when
    non-empty it is written to every DECISION entry under `ablation`, so results are
    self-describing.
    """

    name: str
    model: ChatModel
    tools: ToolRegistry
    params: GenerationParams
    budget: Budget
    system_template: str = REACT_SYSTEM
    ablation: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        """Freeze the ablation settings."""
        object.__setattr__(self, "ablation", freeze_mapping(self.ablation))


class LlmTriageStrategy(ABC):
    """Skeleton of every LLM strategy; subclasses implement `_decide`."""

    def __init__(self, settings: StrategySettings, parts: Collaborators) -> None:
        """Keep the settings and collaborators."""
        self._settings = settings
        self._parts = parts

    @property
    def name(self) -> str:
        """Configured strategy name."""
        return self._settings.name

    @property
    def model(self) -> str:
        """Model id."""
        return self._settings.model.model_id

    def triage(self, alert: Alert, context: RunContext) -> TriageOutcome:
        """Decide for `alert`; model, parse and budget failures end in a forced ESCALATE."""
        system = self._parts.renderer.render(
            self._settings.system_template,
            {"max_steps": self._settings.budget.max_steps},
        )
        session = TriageSession(
            alert,
            context,
            SessionIdentity(self.name, self.model, system.template_version),
            self._settings.model,
            self._settings.budget,
            self._parts.clocks,
        )
        try:
            verdict = self._decide(session, system)
        except ForcedEscalation as exc:
            verdict = Verdict.forced(exc.reason, exc.cause, session.last_gate)
        except TriageBenchError as exc:
            verdict = Verdict.forced(
                f"internal error: {exc}", ForcedCause.INTERNAL, session.last_gate
            )
        verdict = self._with_ablation(verdict)
        if verdict.forced_reason:
            _log.info(
                "forced_escalation",
                run_id=context.run_id,
                strategy=self.name,
                reason=verdict.forced_reason,
            )
        return session.finish(verdict)

    def _with_ablation(self, verdict: Verdict) -> Verdict:
        if not self._settings.ablation:
            return verdict
        details = {**verdict.details, "ablation": thaw(self._settings.ablation)}
        return replace(verdict, details=details)

    @abstractmethod
    def _decide(self, session: TriageSession, system: RenderedPrompt) -> Verdict:
        """Strategy-specific investigation and decision (the Template Method hook)."""

    # Shared steps, used by the concrete strategies.

    def _opening(self, session: TriageSession, system: RenderedPrompt) -> list[ChatMessage]:
        alert_text = self._render(session, "common/alert", alert_variables(session.alert))
        return [ChatMessage.system(system.text), ChatMessage.user(alert_text)]

    def _render(self, session: TriageSession, template: str, variables: dict[str, object]) -> str:
        return render(session, self._parts.renderer, template, variables)

    def _investigate(
        self,
        session: TriageSession,
        messages: list[ChatMessage],
        params: GenerationParams | None = None,
        max_steps: int | None = None,
    ) -> LoopResult:
        return self._parts.loop.run(
            session,
            messages,
            self._settings.tools,
            params or self._settings.params,
            max_steps or self._settings.budget.max_steps,
        )

    def _final_decision(
        self,
        session: TriageSession,
        loop: LoopResult,
        params: GenerationParams | None = None,
    ) -> Reply[ParsedDecision]:
        session.phase = "decide"
        return self._parts.decider.decide(
            session,
            loop.messages,
            params or self._settings.params,
            variables={"stop_reason": str(loop.stop_reason)},
        )

    def _react(
        self, session: TriageSession, system: RenderedPrompt, params: GenerationParams | None = None
    ) -> Reply[ParsedDecision]:
        """Investigate with tools, then ask for the decision without tools."""
        loop = self._investigate(session, self._opening(session, system), params)
        return self._final_decision(session, loop, params)


def verdict_of(parsed: ParsedDecision, gate: GateResult | None = None) -> Verdict:
    """The verdict for a model's own (unforced) decision."""
    return Verdict(
        decision=parsed.decision,
        rationale=parsed.rationale,
        evidence_steps=parsed.evidence_steps,
        benign_evidence_steps=parsed.benign_evidence_steps,
        gate=gate,
    )


__all__ = [
    "Collaborators",
    "LlmTriageStrategy",
    "StopReason",
    "StrategySettings",
    "verdict_of",
]
