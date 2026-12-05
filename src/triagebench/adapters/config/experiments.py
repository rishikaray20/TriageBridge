"""Loads an experiment spec file (`experiments/<name>.yaml`) into an `Experiment`.

The pydantic models check the file's shape (unknown keys rejected, types and bounds); the
`Experiment` dataclass checks the remaining invariants (unique labels, axes, flags).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from triagebench.adapters.config._yaml import read_yaml
from triagebench.application.experiments.spec import Experiment, ExperimentConfig
from triagebench.domain.errors import ConfigurationError, InvariantViolationError
from triagebench.domain.experiment import AlertSet

_NAME = r"^[a-z0-9][a-z0-9_.-]*$"
_DEFAULT: float | None = None  # null temperature = the strategy default


class _Flags(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    lenient_arguments: bool | None = None


class _ConfigEntry(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    strategy: str = Field(min_length=1)
    label: str = ""
    # Any: strategy parameters of any JSON shape, validated by the strategy's factory.
    overrides: dict[str, Any] = Field(default_factory=dict)
    models: list[str] | None = Field(default=None, min_length=1)
    seeds: list[int] | None = Field(default=None, min_length=1)
    temperatures: list[float | None] | None = Field(default=None, min_length=1)


class _SpecFile(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str = Field(pattern=_NAME)
    description: str = ""
    alert_set: AlertSet
    limit: int | None = Field(default=None, ge=1)
    models: list[str] = Field(min_length=1)
    seeds: list[int] = Field(default_factory=lambda: [0], min_length=1)
    temperatures: list[float | None] = Field(default_factory=lambda: [_DEFAULT], min_length=1)
    flags: _Flags = Field(default_factory=_Flags)
    max_attempts: int = Field(default=2, ge=1)
    default_seconds_per_alert: float = Field(gt=0)
    configs: list[_ConfigEntry] = Field(min_length=1)


def _tuple[T](values: list[T] | None) -> tuple[T, ...] | None:
    return None if values is None else tuple(values)


def _to_experiment(parsed: _SpecFile) -> Experiment:
    configs = tuple(
        ExperimentConfig(
            strategy=entry.strategy,
            label=entry.label,
            overrides=entry.overrides,
            models=_tuple(entry.models),
            seeds=_tuple(entry.seeds),
            temperatures=_tuple(entry.temperatures),
        )
        for entry in parsed.configs
    )
    return Experiment(
        name=parsed.name,
        description=parsed.description,
        alert_set=parsed.alert_set,
        limit=parsed.limit,
        models=tuple(parsed.models),
        seeds=tuple(parsed.seeds),
        temperatures=tuple(parsed.temperatures),
        flags=parsed.flags.model_dump(exclude_none=True),
        max_attempts=parsed.max_attempts,
        default_seconds_per_alert=parsed.default_seconds_per_alert,
        configs=configs,
    )


def load_experiment(path: Path) -> Experiment:
    """Read and validate the spec at `path`.

    Raises:
        NotFoundError: If the file is missing.
        ConfigurationError: If the file is malformed or breaks an experiment invariant.
    """
    try:
        return _to_experiment(_SpecFile.model_validate(read_yaml(path)))
    except (ValidationError, InvariantViolationError) as exc:
        msg = f"invalid experiment spec {path}: {exc}"
        raise ConfigurationError(msg) from exc
