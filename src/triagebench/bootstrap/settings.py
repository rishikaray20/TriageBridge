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
    models_config: Path = Path("config/models.yaml")
    strategies_config: Path = Path("config/strategies.yaml")
    checklists_config: Path = Path("config/checklists.yaml")
    reports_config: Path = Path("config/reports.yaml")
    assets_config: Path = Path("config/assets.yaml")
    prompts_dir: Path = Path("prompts")
    runs_dir: Path = Path("data/runs")
    llm_cache: Path = Path("data/cache/llm.sqlite")
    baselines_dir: Path = Path("data/models")
    results_db: Path = Path("data/results/results.duckdb")
    # Reports, false-dismissal files and test locks (committed; ADR 0018, 0019).
    results_dir: Path = Path("results")
    test_sample: Path = Path("config/test_sample.json")
    environment_doc: Path = Path("docs/ENVIRONMENT.md")


class OpenSearchSettings(_Section):
    """Connection and indexing options (dev-only, plain HTTP on localhost)."""

    url: str = "http://localhost:9200"
    index_prefix: str = ""
    request_timeout_seconds: int = Field(default=60, gt=0)
    bulk_batch_size: int = Field(default=2000, gt=0)


class CoverageSettings(_Section):
    """Granularity of coverage gap detection."""

    bucket_minutes: int = Field(default=60, gt=0)
    # Request-driven sources: quiet runs up to this many minutes are not gaps (ADR 0023).
    quiet_tolerance_minutes: dict[str, int] = Field(default_factory=dict)


class LabelSettings(_Section):
    """Labelling methods; the first one is primary."""

    methods: tuple[str, ...] = ("ait-event-v1", "ait-time-v1")
    event_time_tolerance_seconds: int = Field(default=0, ge=0)


class DownloadSettings(_Section):
    """Download budget (the prompt asks for approval above 10 GB)."""

    budget_gb: float = Field(default=10.0, gt=0)


class LlmSettings(_Section):
    """Chat-model backends. Keys for OpenAI-compatible servers come from the environment only."""

    ollama_url: str = "http://localhost:11434"
    request_timeout_seconds: float = Field(default=1800.0, gt=0)
    max_retries: int = Field(default=3, ge=0)
    backoff_seconds: float = Field(default=2.0, gt=0)
    openai_compatible_enabled: bool = False
    openai_compatible_url: str = "http://localhost:8080/v1"
    openai_compatible_api_key_env: str = "TB_OPENAI_API_KEY"
    cache_enabled: bool = True


class InvestigationSettings(_Section):
    """Tool time horizon (ADR 0012) and output budgets."""

    look_back_hours: float = Field(default=24.0, gt=0)
    look_ahead_hours: float = Field(default=1.0, ge=0)
    max_rows: int = Field(default=20, gt=0, le=1000)
    max_result_chars: int = Field(default=2400, gt=200)
    # Repair list-as-string and host-with-IP tool arguments (ADR 0017); false = strict.
    lenient_arguments: bool = True


class DoctorSettings(_Section):
    """`tb env doctor` thresholds (ADR 0024)."""

    min_available_gb: float = Field(default=2.5, gt=0)
    max_wsl_memory_gb: float = Field(default=3.5, gt=0)
    wslconfig_path: Path | None = None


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
    llm: LlmSettings = LlmSettings()
    investigation: InvestigationSettings = InvestigationSettings()
    doctor: DoctorSettings = DoctorSettings()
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
