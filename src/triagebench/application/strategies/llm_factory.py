"""Factories for the LLM strategies and their registration in the `StrategyRegistry`.

Strategy parameters come from `config/strategies.yaml` as JSON; they are validated here
with pydantic (configuration is an edge, ADR 0013) and turned into collaborators.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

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
from triagebench.application.strategies.session import Clocks
from triagebench.application.strategies.tool_loop import ToolLoopRunner
from triagebench.application.tools.registry import ToolRegistry
from triagebench.domain.errors import ConfigurationError
from triagebench.domain.llm import GenerationParams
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

    def settings(self, spec: StrategySpec, model: str, p: _Params, system: str) -> StrategySettings:
        steps = p.max_steps if isinstance(p, _ToolParams) else 1
        tools = ToolRegistry()
        if isinstance(p, _ToolParams):
            tools = self._deps.tools if p.tools is None else self._deps.tools.subset(p.tools)
        return StrategySettings(
            name=spec.name,
            model=self._deps.chat_model(model),
            tools=tools,
            params=self.params(p, p.temperature),
            budget=Budget(steps, p.max_tokens, p.max_seconds),
            system_template=system,
        )

    def parts(self, p: _Params) -> Collaborators:
        identical = p.max_identical_calls if isinstance(p, _ToolParams) else 2
        renderer = self._deps.renderer
        return Collaborators(
            renderer=renderer,
            loop=ToolLoopRunner(renderer, identical),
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
    settings = b.settings(spec, model, p, "react/system")
    parts = b.parts(p)
    challenger = None
    if p.challenger:
        temperature = p.challenger_temperature
        challenger_params = settings.params if temperature is None else b.params(p, temperature)
        challenger = Challenger(
            parts.renderer, parts.decider, ChallengerSettings(challenger_params, p.summary_chars)
        )
    gate = EvidenceSufficiencyGate(b.checklist)
    return EvidenceSufficientStrategy(settings, parts, gate, p.extra_round_steps, challenger)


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
`challenger: true`)."""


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
