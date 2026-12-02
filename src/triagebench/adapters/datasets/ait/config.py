"""Typed view of `config/datasets/ait.yaml` (pydantic at the edge, ADR 0002)."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Literal

import yaml
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from triagebench.domain.dataset import DatasetArtifact
from triagebench.domain.errors import ConfigurationError


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class DatasetInfo(_Frozen):
    """Citation metadata of one dataset."""

    name: str
    version: str
    record_doi: str
    concept_doi: str | None = None


class ArtifactConfig(_Frozen):
    """A downloadable file with its verified size and MD5."""

    name: str
    url: str | None = None
    size_bytes: int = Field(gt=0)
    md5: str = Field(pattern=r"^[0-9a-f]{32}$")

    def to_domain(self, url_template: str) -> DatasetArtifact:
        """Build the domain artifact, filling the URL from the template when absent."""
        return DatasetArtifact(
            name=self.name,
            url=self.url or url_template.format(name=self.name),
            size_bytes=self.size_bytes,
            md5=self.md5,
        )


class ScenarioConfig(_Frozen):
    """One scenario's simulation window and archive."""

    start: AwareDatetime
    end: AwareDatetime
    archive: ArtifactConfig


class SharedArtifacts(_Frozen):
    """Artifacts shared by all scenarios."""

    ait_ads: ArtifactConfig
    ait_ads_phase_labels: ArtifactConfig
    ait_ads_alert_labels: ArtifactConfig


class AitConfig(_Frozen):
    """The complete AIT dataset configuration."""

    log_dataset: DatasetInfo
    alert_dataset: DatasetInfo
    alert_sources: tuple[Literal["wazuh", "aminer"], ...]
    shared_artifacts: SharedArtifacts
    scenarios: dict[str, ScenarioConfig]
    archive_url_template: str
    excluded_hosts: tuple[str, ...]
    excluded_log_globs: tuple[str, ...]

    def scenario(self, name: str) -> ScenarioConfig:
        """Return one scenario's config.

        Raises:
            ConfigurationError: If the scenario is not configured.
        """
        try:
            return self.scenarios[name]
        except KeyError:
            known = ", ".join(self.scenarios)
            msg = f"unknown scenario {name!r}; configured: {known}"
            raise ConfigurationError(msg) from None

    def window_bounds(self, name: str) -> tuple[datetime, datetime]:
        """Return `(start, end)` of a scenario's simulation."""
        config = self.scenario(name)
        return config.start, config.end


def load_ait_config(path: Path) -> AitConfig:
    """Read and validate the AIT dataset configuration file.

    Raises:
        ConfigurationError: If the file is missing or invalid.
    """
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except OSError as exc:
        msg = f"cannot read dataset config {path}: {exc}"
        raise ConfigurationError(msg) from exc
    try:
        return AitConfig.model_validate(raw)
    except ValueError as exc:
        msg = f"invalid dataset config {path}: {exc}"
        raise ConfigurationError(msg) from exc
