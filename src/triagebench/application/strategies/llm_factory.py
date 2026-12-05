"""Factories for the LLM strategies and their registration in the `StrategyRegistry`.

Strategy parameters come from `config/strategies.yaml` as JSON; they are validated here
with pydantic (configuration is an edge, ADR 0013) and turned into collaborators.

Ablation parameters (E3, docs/notes/ablations.md): every tool-using kind accepts
`status_view` (`full` | `coverage_blind`); `evidence_sufficient` also accepts
`gate_requirements` (subset of `GateRequirement`, default all four) and `review`
(`none` | `challenger` | `same_context`; `challenger: true` still means `challenger`).
The settings in effect are written to every DECISION entry under `ablation`.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from triagebench.application.strategies.ablation import (
    check_gate_feasible,
    system_template,
    view_conflicts,
)
from triagebench.application.strategies.base import (
    Collaborators,
    LlmTriageStrategy,
    StrategySettings,
)
from triagebench.application.strategies.baselines import (
    CoveStrategy,
    DirectPromptStrategy,
    ReactStrategy,
    SelfConsistencyStrategy,
    SelfRefineStrategy,
)
from triagebench.application.strategies.budget import Budget
from triagebench.application.strategies.checklist import Checklist
from triagebench.application.strategies.decide import DecisionRequester
from triagebench.application.strategies.evidence import (
    Challenger,
    ChallengerSettings,
    EvidenceSufficientStrategy,
)
from triagebench.application.strategies.gate import EvidenceSufficiencyGate
from triagebench.application.strategies.protocol import DecisionParser
from triagebench.application.strategies.registry import (
    StrategyFactory,
    StrategyRegistry,
    StrategySpec,
)
from triagebench.application.strategies.review import (
    DismissalReviewer,
    ReviewMode,
    SameContextReviewer,
)
from triagebench.application.strategies.session import Clocks
from triagebench.application.strategies.tool_loop import ToolLoopRunner
from triagebench.application.strategies.views import FULL_VIEW, StatusView, view_for
from triagebench.application.tools.registry import ToolRegistry
from triagebench.domain.errors import ConfigurationError
from triagebench.domain.llm import GenerationParams
from triagebench.domain.triage import GateRequirement
from triagebench.ports.llm import ChatModel
from triagebench.ports.prompts import PromptRenderer
from triagebench.ports.strategy import TriageStrategy

DIRECT_SYSTEM = "direct/system"


@dataclass(frozen=True, slots=True)
class LlmStrategyDeps:
    """Everything the LLM strategy factories need; built once by the container."""

    chat_model: Callable[[str], ChatModel]
    tools: ToolRegistry
    renderer: PromptRenderer
    checklist: Checklist
    params: GenerationParams
    clock: Callable[[], float]
    wall_clock: Callable[[], datetime]


class _Params(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    max_tokens: int = Field(default=60_000, gt=0)
    max_seconds: float = Field(default=1800.0, gt=0)
    temperature: float | None = Field(default=None, ge=0.0, le=2.0)
    seed: int | None = None


class _ToolParams(_Params):
    tools: tuple[str, ...] | None = None
    max_steps: int = Field(default=8, ge=1, le=32)
    max_identical_calls: int = Field(default=2, ge=2, le=5)
    status_view: StatusView = StatusView.FULL


class _SelfConsistencyParams(_ToolParams):
    samples: int = Field(default=3, ge=1, le=20)
    seeds: tuple[int, ...] = ()

    @model_validator(mode="after")
    def _seeds_match(self) -> _SelfConsistencyParams:
        if len(self.seeds) != self.samples:
            msg = f"self_consistency needs one seed per sample ({self.samples})"
            raise ValueError(msg)
        return self


class _SelfRefineParams(_ToolParams):
    refine_rounds: int = Field(default=1, ge=1, le=4)


class _CoveParams(_ToolParams):
    verification_questions: int = Field(default=3, ge=1, le=6)


class _EvidenceParams(_ToolParams):
    extra_round_steps: int = Field(default=4, ge=1, le=16)
    challenger: bool = False
    challenger_temperature: float | None = Field(default=None, ge=0.0, le=2.0)
    summary_chars: int = Field(default=300, ge=80, le=2000)
    # None = all four requirements.
    gate_requirements: tuple[GateRequirement, ...] | None = None
    # None = derived from `challenger`.
    review: ReviewMode | None = None

    @property
    def enforced(self) -> tuple[GateRequirement, ...]:
        wanted = set(GateRequirement if self.gate_requirements is None else self.gate_requirements)
        return tuple(r for r in GateRequirement if r in wanted)

    @property
    def review_mode(self) -> ReviewMode:
        if self.review is not None:
            return self.review
        return ReviewMode.CHALLENGER if self.challenger else ReviewMode.NONE

    @model_validator(mode="after")
    def _consistent(self) -> _EvidenceParams:
        problems = [
            "gate_requirements must name at least one requirement"
            if self.gate_requirements == ()
            else "",
            f"challenger: true contradicts review: {self.review}"
            if self.challenger and self.review not in {None, ReviewMode.CHALLENGER}
            else "",
            f"extra_round_steps ({self.extra_round_steps}) must not exceed max_steps "
            f"({self.max_steps})"
            if self.extra_round_steps > self.max_steps
            else "",
        ]
        conflicts = view_conflicts(self.status_view, self.enforced)
        if conflicts:
            problems.append(
                f"status_view {self.status_view} hides empty-result coverage, so the gate "
                f"must not enforce {[str(c) for c in conflicts]}"
            )
        message = "; ".join(p for p in problems if p)
        if message:
            raise ValueError(message)
        return self


def _validate[P: BaseModel](model: type[P], spec: StrategySpec) -> P:
    try:
        return model.model_validate(dict(spec.params))
    except ValidationError as exc:
        msg = f"invalid parameters for strategy {spec.name!r}: {exc}"
        raise ConfigurationError(msg) from exc


class _Builder:
    """Turns validated parameters into settings and collaborators."""

    def __init__(self, deps: LlmStrategyDeps) -> None:
        self._deps = deps

    @property
    def checklist(self) -> Checklist:
        return self._deps.checklist

    def params(self, p: _Params, temperature: float | None = None) -> GenerationParams:
        base = self._deps.params
        return replace(
            base,
            temperature=base.temperature if temperature is None else temperature,
            seed=base.seed if p.seed is None else p.seed,
        )

    def settings(
        self,
        spec: StrategySpec,
        model: str,
        p: _Params,
        system: str,
        ablation: Mapping[str, object] | None = None,
    ) -> StrategySettings:
        steps = p.max_steps if isinstance(p, _ToolParams) else 1
        tools = self.tools(p)
        record: dict[str, object] = {}
        if isinstance(p, _ToolParams):
            system = system_template(p.status_view, system)
            record = {
                "status_view": str(p.status_view),
                "tools": sorted(tools.names),
                "max_steps": p.max_steps,
                **(ablation or {}),
            }
        return StrategySettings(
            name=spec.name,
            model=self._deps.chat_model(model),
            tools=tools,
            params=self.params(p, p.temperature),
            budget=Budget(steps, p.max_tokens, p.max_seconds),
            system_template=system,
            ablation=record,
        )

    def tools(self, p: _Params) -> ToolRegistry:
        if not isinstance(p, _ToolParams):
            return ToolRegistry()
        return self._deps.tools if p.tools is None else self._deps.tools.subset(p.tools)

    def parts(self, p: _Params) -> Collaborators:
        identical = p.max_identical_calls if isinstance(p, _ToolParams) else 2
        view = view_for(p.status_view) if isinstance(p, _ToolParams) else FULL_VIEW
        renderer = self._deps.renderer
        return Collaborators(
            renderer=renderer,
            loop=ToolLoopRunner(renderer, identical, view),
            decider=DecisionRequester(renderer, DecisionParser()),
            clocks=Clocks(self._deps.clock, self._deps.wall_clock),
        )


def _direct(b: _Builder, spec: StrategySpec, model: str) -> LlmTriageStrategy:
    p = _validate(_Params, spec)
    return DirectPromptStrategy(b.settings(spec, model, p, DIRECT_SYSTEM), b.parts(p))


def _react(b: _Builder, spec: StrategySpec, model: str) -> LlmTriageStrategy:
    p = _validate(_ToolParams, spec)
    return ReactStrategy(b.settings(spec, model, p, "react/system"), b.parts(p))


def _self_consistency(b: _Builder, spec: StrategySpec, model: str) -> LlmTriageStrategy:
    p = _validate(_SelfConsistencyParams, spec)
    settings = b.settings(spec, model, p, "react/system")
    return SelfConsistencyStrategy(settings, b.parts(p), p.seeds)


def _self_refine(b: _Builder, spec: StrategySpec, model: str) -> LlmTriageStrategy:
    p = _validate(_SelfRefineParams, spec)
    settings = b.settings(spec, model, p, "react/system")
    return SelfRefineStrategy(settings, b.parts(p), p.refine_rounds)


def _cove(b: _Builder, spec: StrategySpec, model: str) -> LlmTriageStrategy:
    p = _validate(_CoveParams, spec)
    settings = b.settings(spec, model, p, "react/system")
    return CoveStrategy(settings, b.parts(p), p.verification_questions)


def _evidence(b: _Builder, spec: StrategySpec, model: str) -> LlmTriageStrategy:
    p = _validate(_EvidenceParams, spec)
    ablation = {
        "gate_requirements": [str(r) for r in p.enforced],
        "review": str(p.review_mode),
        "extra_round_steps": p.extra_round_steps,
    }
    settings = b.settings(spec, model, p, "react/system", ablation)
    check_gate_feasible(spec.name, p.enforced, settings.tools.names, b.checklist)
    parts = b.parts(p)
    gate = EvidenceSufficiencyGate(b.checklist, p.enforced)
    reviewer = _reviewer(b, p, settings, parts)
    return EvidenceSufficientStrategy(settings, parts, gate, p.extra_round_steps, reviewer)


def _reviewer(
    b: _Builder, p: _EvidenceParams, settings: StrategySettings, parts: Collaborators
) -> DismissalReviewer | None:
    mode = p.review_mode
    if mode is ReviewMode.NONE:
        return None
    temperature = p.challenger_temperature
    params = settings.params if temperature is None else b.params(p, temperature)
    if mode is ReviewMode.SAME_CONTEXT:
        return SameContextReviewer(parts.renderer, parts.decider, params)
    view = view_for(p.status_view)
    return Challenger(
        parts.renderer, parts.decider, ChallengerSettings(params, p.summary_chars, view)
    )


type _KindFactory = Callable[[_Builder, StrategySpec, str], LlmTriageStrategy]

LLM_KINDS: Mapping[str, _KindFactory] = {
    "direct_prompt": _direct,
    "react": _react,
    "self_consistency": _self_consistency,
    "self_refine": _self_refine,
    "cove": _cove,
    "evidence_sufficient": _evidence,
}
"""Strategy kinds provided by this package (the challenger is `evidence_sufficient` with
`challenger: true` or `review: challenger`; the same-context review `review: same_context`)."""


def _bind(builder: _Builder, factory: _KindFactory) -> StrategyFactory:
    def build(spec: StrategySpec, model: str) -> TriageStrategy:
        return factory(builder, spec, model)

    return build


def register_llm_strategies(registry: StrategyRegistry, deps: LlmStrategyDeps) -> None:
    """Register a factory for every LLM strategy kind in `registry`.

    Raises:
        ConfigurationError: If a kind is already registered.
    """
    builder = _Builder(deps)
    for kind, factory in LLM_KINDS.items():
        registry.register(kind, _bind(builder, factory))
