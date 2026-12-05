"""The strategy registry: builds named strategies from configuration specs.

Open for extension: a new strategy kind registers a factory; existing strategies, the
registry and the CLI stay unchanged. Specs come from `config/strategies.yaml` (loaded and
validated by an adapter, since YAML is an edge concern).
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field

from triagebench.domain.errors import ConfigurationError, InvariantViolationError
from triagebench.domain.frozen import freeze_mapping
from triagebench.ports.strategy import TriageStrategy


@dataclass(frozen=True, slots=True)
class StrategySpec:
    """One configured strategy: its name, its kind (factory key) and its parameters."""

    name: str
    kind: str
    # Kind-specific JSON parameters from the YAML file (frozen on construction).
    params: Mapping[str, object] = field(default_factory=dict)
    description: str = ""

    def __post_init__(self) -> None:
        """Require a name and kind; freeze the parameters."""
        if not self.name.strip() or not self.kind.strip():
            raise InvariantViolationError("StrategySpec needs a name and a kind")
        object.__setattr__(self, "params", freeze_mapping(self.params))


type StrategyFactory = Callable[[StrategySpec, str], TriageStrategy]
"""Builds a strategy from its spec and a model name (ignored by model-free baselines)."""


class StrategyRegistry:
    """Maps strategy kinds to factories and configured names to specs."""

    def __init__(self, specs: Iterable[StrategySpec] = ()) -> None:
        """Start with the configured `specs` and no factories."""
        self._factories: dict[str, StrategyFactory] = {}
        self._specs: dict[str, StrategySpec] = {}
        for spec in specs:
            if spec.name in self._specs:
                msg = f"strategy {spec.name!r} is configured twice"
                raise ConfigurationError(msg)
            self._specs[spec.name] = spec

    def register(self, kind: str, factory: StrategyFactory) -> None:
        """Register the factory for a strategy kind.

        Raises:
            ConfigurationError: If the kind already has a factory.
        """
        if kind in self._factories:
            msg = f"strategy kind {kind!r} is already registered"
            raise ConfigurationError(msg)
        self._factories[kind] = factory

    @property
    def names(self) -> tuple[str, ...]:
        """Configured strategy names."""
        return tuple(self._specs)

    def spec(self, name: str) -> StrategySpec:
        """The spec of a configured strategy.

        Raises:
            ConfigurationError: If no strategy has this name.
        """
        try:
            return self._specs[name]
        except KeyError:
            msg = f"unknown strategy {name!r}; configured: {list(self._specs)}"
            raise ConfigurationError(msg) from None

    def build(self, name: str, model: str) -> TriageStrategy:
        """Build the named strategy for `model`.

        Raises:
            ConfigurationError: If the strategy or its kind is unknown.
        """
        return self._make(self.spec(name), name, model)

    def variant(
        self, name: str, model: str, overrides: Mapping[str, object], label: str = ""
    ) -> TriageStrategy:
        """Build the named strategy with some parameters overridden (ablations, budgets).

        The variant is named `label` (default: the configured name), so ledgers and results
        distinguish it; the kind's factory validates the merged parameters as usual.

        Raises:
            ConfigurationError: If the strategy, its kind or a merged parameter is invalid.
        """
        base = self.spec(name)
        spec = StrategySpec(
            name=label or base.name,
            kind=base.kind,
            params={**base.params, **overrides},
            description=base.description,
        )
        return self._make(spec, name, model)

    def _make(self, spec: StrategySpec, name: str, model: str) -> TriageStrategy:
        factory = self._factories.get(spec.kind)
        if factory is None:
            msg = f"no factory for kind {spec.kind!r} (strategy {name!r})"
            raise ConfigurationError(msg)
        return factory(spec, model)
