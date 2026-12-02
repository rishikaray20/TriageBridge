"""Typed settings: `config/default.yaml`, overridden by `TB_*` environment variables.

Precedence (highest first): constructor arguments, environment (`TB_OPENSEARCH__URL=...`),
the YAML file (`TB_CONFIG_FILE`, default `config/default.yaml`), field defaults.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from pydantic_settings import (
    BaseSettings,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
    YamlConfigSettingsSource,
)

DEFAULT_CONFIG_FILE = Path("config/default.yaml")


class _Section(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class PathSettings(_Section):
    """Filesystem locations, relative to the working directory unless absolute."""

    data_dir: Path = Path("data")
    raw_dir: Path = Path("data/raw")
    state_dir: Path = Path("data/state")
    ground_truth_db: Path = Path("data/ground_truth/labels.sqlite")
    data_report: Path = Path("docs/data_report.md")
    splits_config: Path = Path("config/splits.yaml")
    splits_manifest: Path = Path("config/splits.manifest.json")
    splits_lock: Path = Path("config/splits.lock")
    datasets_config: Path = Path("config/datasets/ait.yaml")
    compose_file: Path = Path("docker-compose.yml")


class OpenSearchSettings(_Section):
    """Connection and indexing options (dev-only, plain HTTP on localhost)."""

    url: str = "http://localhost:9200"
    index_prefix: str = ""
    request_timeout_seconds: int = Field(default=60, gt=0)
    bulk_batch_size: int = Field(default=2000, gt=0)


class CoverageSettings(_Section):
    """Granularity of coverage gap detection."""

    bucket_minutes: int = Field(default=60, gt=0)


class LabelSettings(_Section):
    """Labelling methods; the first one is primary."""

    methods: tuple[str, ...] = ("ait-event-v1", "ait-time-v1")
    event_time_tolerance_seconds: int = Field(default=0, ge=0)


class DownloadSettings(_Section):
    """Download budget (the prompt asks for approval above 10 GB)."""

    budget_gb: float = Field(default=10.0, gt=0)


class LoggingSettings(_Section):
    """structlog output."""

    level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    json_format: bool = True


class Settings(BaseSettings):
    """All settings."""

    model_config = SettingsConfigDict(
        env_prefix="TB_", env_nested_delimiter="__", extra="forbid", frozen=True
    )

    paths: PathSettings = PathSettings()
    opensearch: OpenSearchSettings = OpenSearchSettings()
    coverage: CoverageSettings = CoverageSettings()
    labels: LabelSettings = LabelSettings()
    downloads: DownloadSettings = DownloadSettings()
    logging: LoggingSettings = LoggingSettings()

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,  # noqa: ARG003 - .env is not used
        file_secret_settings: PydanticBaseSettingsSource,  # noqa: ARG003 - no secrets
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        """Use constructor arguments, then environment, then the YAML file."""
        config_file = Path(os.environ.get("TB_CONFIG_FILE", str(DEFAULT_CONFIG_FILE)))
        yaml_source = YamlConfigSettingsSource(settings_cls, yaml_file=config_file)
        return (init_settings, env_settings, yaml_source)
