"""Experiments: a validated spec expanded into `RunConfig`s (ADR 0018).

`Experiment` is the plain, frozen form of an experiment spec file; the YAML edge
(`adapters/config/experiments.py`) validates the file with pydantic and builds it. The
experiment id is the first 16 hex characters of the canonical hash of `canonical_dict`, so
any edit of the spec creates a new experiment instead of mixing results.
"""

from __future__ import annotations

import itertools
from collections.abc import Mapping
from dataclasses import dataclass, field

from triagebench.domain.errors import InvariantViolationError
from triagebench.domain.experiment import AlertSet, RunConfig, canonical_hash
from triagebench.domain.frozen import freeze_mapping, thaw

KNOWN_FLAGS: Mapping[str, type[object]] = {"lenient_arguments": bool}
"""Experiment-wide flags the runner passes to `StrategyBuilder.build`, with their types."""


_MAX_TEMPERATURE = 2.0

type Axes = tuple[tuple[str, ...], tuple[int, ...], tuple[float | None, ...]]
"""Models, seeds and temperatures of one config."""


def _check_axes(axes: Axes) -> None:
    models, seeds, temps = axes
    if not models or not seeds or not temps:
        raise InvariantViolationError("models, seeds and temperatures must not be empty")
    if any(not model.strip() for model in models):
        raise InvariantViolationError("model names must not be blank")
    if any(t is not None and not 0.0 <= t <= _MAX_TEMPERATURE for t in temps):
        raise InvariantViolationError("temperatures must be null or in [0, 2]")
    for axis in (models, seeds, temps):
        if len(set(axis)) != len(axis):
            raise InvariantViolationError(f"repeated value in {list(axis)}")


@dataclass(frozen=True, slots=True)
class ExperimentConfig:
    """One `configs` entry: a strategy variant, optionally with its own model/seed lists."""

    strategy: str
    label: str = ""
    overrides: Mapping[str, object] = field(default_factory=dict)
    models: tuple[str, ...] | None = None
    seeds: tuple[int, ...] | None = None
    temperatures: tuple[float | None, ...] | None = None

    def __post_init__(self) -> None:
        """Require a strategy; default the label; freeze the overrides."""
        if not self.strategy.strip():
            raise InvariantViolationError("an experiment config needs a strategy")
        if not self.label.strip():
            object.__setattr__(self, "label", self.strategy)
        object.__setattr__(self, "overrides", freeze_mapping(self.overrides))

    def to_canonical_dict(self) -> dict[str, object]:
        """Plain form (part of the experiment hash)."""
        return {
            "strategy": self.strategy,
            "label": self.label,
            "overrides": thaw(self.overrides),
            "models": list(self.models) if self.models is not None else None,
            "seeds": list(self.seeds) if self.seeds is not None else None,
            "temperatures": list(self.temperatures) if self.temperatures is not None else None,
        }


@dataclass(frozen=True, slots=True)
class Experiment:
    """A validated experiment spec (see `docs/PLAN_PHASE3.md`, "Spec format")."""

    name: str
    alert_set: AlertSet
    models: tuple[str, ...]
    configs: tuple[ExperimentConfig, ...]
    default_seconds_per_alert: float
    description: str = ""
    limit: int | None = None
    seeds: tuple[int, ...] = (0,)
    temperatures: tuple[float | None, ...] = (None,)
    flags: Mapping[str, object] = field(default_factory=dict)
    max_attempts: int = 2

    def __post_init__(self) -> None:
        """Check names, limits, axes, flags and label uniqueness; freeze the flags."""
        if not self.name.strip() or not self.configs:
            raise InvariantViolationError("an experiment needs a name and at least one config")
        if self.limit is not None and self.limit < 1:
            raise InvariantViolationError("limit must be >= 1")
        if self.max_attempts < 1 or self.default_seconds_per_alert <= 0:
            raise InvariantViolationError("max_attempts >= 1 and default_seconds_per_alert > 0")
        _check_axes((self.models, self.seeds, self.temperatures))
        for config in self.configs:
            _check_axes(self.axes(config))
        _check_flags(self.flags)
        labels = [config.label for config in self.configs]
        repeated = sorted({label for label in labels if labels.count(label) > 1})
        if repeated:
            raise InvariantViolationError(f"config labels must be unique, repeated: {repeated}")
        object.__setattr__(self, "flags", freeze_mapping(self.flags))

    def to_canonical_dict(self) -> dict[str, object]:
        """Plain form of the whole spec (after defaulting) used for the experiment id."""
        return {
            "name": self.name,
            "description": self.description,
            "alert_set": str(self.alert_set),
            "limit": self.limit,
            "models": list(self.models),
            "seeds": list(self.seeds),
            "temperatures": list(self.temperatures),
            "flags": thaw(self.flags),
            "max_attempts": self.max_attempts,
            "default_seconds_per_alert": self.default_seconds_per_alert,
            "configs": [config.to_canonical_dict() for config in self.configs],
        }

    @property
    def experiment_id(self) -> str:
        """First 16 hex characters of the canonical spec hash."""
        return canonical_hash(self.to_canonical_dict())[:16]

    def expand(self) -> tuple[RunConfig, ...]:
        """Every `RunConfig`: per config, models x seeds x temperatures (in spec order)."""
        expanded: list[RunConfig] = []
        for config in self.configs:
            axes = itertools.product(*self.axes(config))
            expanded.extend(
                RunConfig(
                    strategy=config.strategy,
                    model=model,
                    seed=seed,
                    temperature=temperature,
                    overrides=config.overrides,
                    label=config.label,
                )
                for model, seed, temperature in axes
            )
        return tuple(expanded)

    def axes(self, config: ExperimentConfig) -> Axes:
        """The config's models, seeds and temperatures (its own lists override the spec's)."""
        return (
            self.models if config.models is None else config.models,
            self.seeds if config.seeds is None else config.seeds,
            self.temperatures if config.temperatures is None else config.temperatures,
        )

    def models_used(self) -> tuple[str, ...]:
        """Distinct models of the expansion, in first-use order."""
        return tuple(dict.fromkeys(run.model for run in self.expand()))


def _check_flags(flags: Mapping[str, object]) -> None:
    for key, value in flags.items():
        expected = KNOWN_FLAGS.get(key)
        if expected is None:
            msg = f"unknown experiment flag {key!r}; known: {sorted(KNOWN_FLAGS)}"
            raise InvariantViolationError(msg)
        if not isinstance(value, expected):
            msg = f"flag {key!r} must be {expected.__name__}, got {type(value).__name__}"
            raise InvariantViolationError(msg)
