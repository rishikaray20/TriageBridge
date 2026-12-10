"""Loads `config/reports.yaml`: evaluation settings per experiment report (ADR 0026)."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from triagebench.adapters.config._yaml import read_yaml
from triagebench.domain.errors import ConfigurationError
from triagebench.ports.reporting import ReportDefaults


class _Comparison(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    a: str = Field(min_length=1)
    b: str = Field(min_length=1)
    family: str = Field(min_length=1)


class _Entry(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    reference: str | None = Field(default=None, min_length=1)
    resamples: int = Field(default=10_000, ge=100)
    seed: int = 20261205
    comparisons: list[_Comparison] = Field(default_factory=list)


class _ReportsFile(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    version: int = Field(ge=1)
    experiments: dict[str, _Entry] = Field(default_factory=dict)


def load_report_defaults(path: Path) -> Mapping[str, ReportDefaults]:
    """Settings by experiment name; an experiment that is not listed uses the defaults.

    Raises:
        NotFoundError: If the file is missing.
        ConfigurationError: If the file is malformed.
    """
    try:
        parsed = _ReportsFile.model_validate(read_yaml(path))
    except ValidationError as exc:
        raise ConfigurationError(f"invalid reports file {path}: {exc}") from exc
    return {
        name: ReportDefaults(
            entry.reference,
            entry.resamples,
            entry.seed,
            tuple((c.a, c.b, c.family) for c in entry.comparisons),
        )
        for name, entry in parsed.experiments.items()
    }
