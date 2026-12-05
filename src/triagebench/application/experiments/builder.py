"""`StrategyBuilder` over the strategy registry (ADR 0018).

Experiment-wide flags select a registry (e.g. lenient or strict tool arguments, ADR 0017);
the run config's overrides, and for model-backed strategies its seed and temperature, become
parameter overrides of a `StrategyRegistry.variant`.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping

from triagebench.application.strategies.registry import StrategyRegistry
from triagebench.domain.errors import ConfigurationError
from triagebench.domain.experiment import RunConfig
from triagebench.ports.strategy import TriageStrategy

KNOWN_FLAGS = frozenset({"lenient_arguments"})
DEFAULT_SEED = 0


class RegistryStrategyBuilder:
    """Builds strategy variants; `registry_for(lenient_arguments)` supplies the registry."""

    def __init__(
        self,
        registry_for: Callable[[bool], StrategyRegistry],
        model_free_kinds: frozenset[str],
    ) -> None:
        """`model_free_kinds` are kinds without a model (no seed or temperature)."""
        self._registry_for = registry_for
        self._model_free = model_free_kinds

    def build(self, config: RunConfig, flags: Mapping[str, object]) -> TriageStrategy:
        """Build the variant `config.label` of `config.strategy` for `config.model`.

        Raises:
            ConfigurationError: If a flag is unknown or invalid, or the variant is invalid.
        """
        registry = self._registry_for(_lenient(flags))
        overrides = dict(config.overrides)
        if registry.spec(config.strategy).kind not in self._model_free:
            if config.seed != DEFAULT_SEED:
                overrides["seed"] = config.seed
            if config.temperature is not None:
                overrides["temperature"] = config.temperature
        return registry.variant(config.strategy, config.model, overrides, label=config.label)


def _lenient(flags: Mapping[str, object]) -> bool:
    unknown = sorted(set(flags) - KNOWN_FLAGS)
    if unknown:
        msg = f"unknown experiment flags {unknown}; known: {sorted(KNOWN_FLAGS)}"
        raise ConfigurationError(msg)
    value = flags.get("lenient_arguments", True)
    if not isinstance(value, bool):
        msg = f"flag lenient_arguments must be true or false, got {value!r}"
        raise ConfigurationError(msg)
    return value
