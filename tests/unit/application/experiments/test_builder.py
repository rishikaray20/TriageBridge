"""RegistryStrategyBuilder: flags pick the registry; overrides, seed and temperature apply."""

from __future__ import annotations

from dataclasses import dataclass

import pytest

from tests.builders import alert
from tests.fakes_ledger import InMemoryLedger
from triagebench.application.experiments.builder import RegistryStrategyBuilder
from triagebench.application.strategies.registry import StrategyRegistry, StrategySpec
from triagebench.domain.errors import ConfigurationError
from triagebench.domain.experiment import RunConfig
from triagebench.domain.triage import TriageDecision, TriageOutcome
from triagebench.ports.strategy import RunContext

pytestmark = pytest.mark.unit


@dataclass(frozen=True)
class Built:
    """A strategy that remembers the spec it was built from."""

    spec: StrategySpec
    model: str
    registry: str

    @property
    def name(self) -> str:
        """Variant name."""
        return self.spec.name

    def triage(self, alert: object, context: RunContext) -> TriageOutcome:  # noqa: ARG002
        """Never used here."""
        return TriageOutcome("a", TriageDecision.ESCALATE, (), "", self.name, self.model)


def _registry(tag: str) -> StrategyRegistry:
    registry = StrategyRegistry(
        [StrategySpec("react", "react", {"max_steps": 8}), StrategySpec("all", "escalate_all")]
    )

    def factory(spec: StrategySpec, model: str) -> Built:
        return Built(spec, model, tag)

    for kind in ("react", "escalate_all"):
        registry.register(kind, factory)
    return registry


REGISTRIES = {True: _registry("lenient"), False: _registry("strict")}
BUILDER = RegistryStrategyBuilder(REGISTRIES.__getitem__, frozenset({"escalate_all"}))


def _built(config: RunConfig, flags: dict[str, object] | None = None) -> Built:
    strategy = BUILDER.build(config, flags or {})
    assert isinstance(strategy, Built)
    return strategy


def test_overrides_label_and_default_registry() -> None:
    built = _built(RunConfig("react", "m", overrides={"max_steps": 4}, label="react-4"))
    assert (built.name, built.model, built.registry) == ("react-4", "m", "lenient")
    assert dict(built.spec.params) == {"max_steps": 4}
    outcome = built.triage(alert(), RunContext("r", InMemoryLedger()))
    assert outcome.decision is TriageDecision.ESCALATE


def test_seed_and_temperature_only_for_model_backed_kinds() -> None:
    built = _built(RunConfig("react", "m", seed=7, temperature=0.5))
    assert dict(built.spec.params) == {"max_steps": 8, "seed": 7, "temperature": 0.5}
    default_seed = _built(RunConfig("react", "m"))
    assert "seed" not in default_seed.spec.params
    classical = _built(RunConfig("all", "none", seed=7, temperature=0.5))
    assert dict(classical.spec.params) == {}


def test_strict_flag_selects_the_strict_registry() -> None:
    assert _built(RunConfig("react", "m"), {"lenient_arguments": False}).registry == "strict"


@pytest.mark.parametrize(
    "flags", [{"unknown": True}, {"lenient_arguments": "yes"}], ids=["unknown", "not-bool"]
)
def test_invalid_flags(flags: dict[str, object]) -> None:
    with pytest.raises(ConfigurationError):
        BUILDER.build(RunConfig("react", "m"), flags)
