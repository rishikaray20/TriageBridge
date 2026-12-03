"""Loads `config/strategies.yaml` into `StrategySpec`s.

Only the common shape (name, kind, description, params) is validated here; each kind's
factory validates its own parameters when the strategy is built.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from triagebench.adapters.config._yaml import read_yaml
from triagebench.application.strategies.registry import StrategySpec
from triagebench.domain.errors import ConfigurationError

_NAME = r"^[a-z][a-z0-9_]*$"


class _StrategyEntry(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str = Field(pattern=_NAME)
    kind: str = Field(pattern=_NAME)
    description: str = ""
    # Any: kind-specific JSON parameters of any shape, validated by the kind's factory.
    params: dict[str, Any] = Field(default_factory=dict)


class _StrategiesFile(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    version: int = Field(ge=1)
    strategies: list[_StrategyEntry]


def load_strategy_specs(path: Path) -> tuple[StrategySpec, ...]:
    """Return the configured strategies in file order.

    Raises:
        NotFoundError: If the file is missing.
        ConfigurationError: If the file is malformed or a name repeats.
    """
    try:
        parsed = _StrategiesFile.model_validate(read_yaml(path))
    except ValidationError as exc:
        msg = f"invalid strategies file {path}: {exc}"
        raise ConfigurationError(msg) from exc
    names = [entry.name for entry in parsed.strategies]
    repeated = sorted({name for name in names if names.count(name) > 1})
    if repeated:
        msg = f"strategies configured twice in {path}: {repeated}"
        raise ConfigurationError(msg)
    return tuple(
        StrategySpec(entry.name, entry.kind, entry.params, entry.description)
        for entry in parsed.strategies
    )
