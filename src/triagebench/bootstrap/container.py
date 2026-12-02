"""The composition root: the only place where concrete adapters are constructed and wired.

Interfaces (the CLI) ask the container for application services; they never import
adapters. Ground-truth adapters are wired only by the data-building factories below
(`label_build_service`, `data_report_service`, `split_freeze_service`), as ADR 0006 requires.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta
from functools import cached_property
from types import TracebackType
from typing import Self

import httpx

from triagebench.adapters.datasets.ait.alerts import AitAminerAlertSource, AitWazuhAlertSource
from triagebench.adapters.datasets.ait.catalog import AitScenarioCatalog
from triagebench.adapters.datasets.ait.config import AitConfig, load_ait_config
from triagebench.adapters.datasets.ait.layout import AitLayout
from triagebench.adapters.datasets.ait.log_files import AitLogFileSource
from triagebench.adapters.datasets.ait.parsers import ait_parser_table
from triagebench.adapters.datasets.ait.provider import AitDatasetProvider
from triagebench.adapters.ground_truth.ait_labels import (
    EVENT_METHOD,
    TIME_METHOD,
    AitEventLabelProvider,
    AitTimeLabelProvider,
)
from triagebench.adapters.ground_truth.sqlite_repository import SqliteGroundTruthRepository
from triagebench.adapters.opensearch.alerts import OpenSearchAlertStore
from triagebench.adapters.opensearch.coverage import OpenSearchCoverageInspector
from triagebench.adapters.opensearch.gateway import OpenSearchGateway, build_client
from triagebench.adapters.opensearch.mappings import IndexNames
from triagebench.adapters.opensearch.telemetry import (
    OpenSearchTelemetryQuery,
    OpenSearchTelemetryWriter,
)
from triagebench.adapters.storage.checkpoints import JsonCheckpointStore
from triagebench.adapters.storage.markdown_report import MarkdownDataReportWriter
from triagebench.adapters.storage.splits import FileSplitStore
from triagebench.adapters.system.compose_lab import ComposeLabController
from triagebench.adapters.system.tools import default_probes
from triagebench.application.datasets import GIGABYTE, DatasetDownloadService
from triagebench.application.environment import EnvironmentCheckService
from triagebench.application.ingestion import AlertLoadingService, TelemetryIngestionService
from triagebench.application.lab import LabService
from triagebench.application.labels import GroundTruthBuildService
from triagebench.application.parsing import ParserRegistry
from triagebench.application.reporting import DataReportService
from triagebench.application.splits import SplitFreezeService, SplitGuard
from triagebench.bootstrap.settings import Settings
from triagebench.domain.errors import ConfigurationError
from triagebench.ports.alerts import AlertSource
from triagebench.ports.datasets import ScenarioCatalog
from triagebench.ports.ground_truth import LabelProvider
from triagebench.ports.system import ProgressSink
from triagebench.ports.telemetry import CoverageInspector, TelemetryQuery

_ALERT_LABEL_SOURCE = "AIT-ADS alerts_csv.zip event_label (ait-aecid/alert-data-set@5459b57)"
_PHASE_LABEL_SOURCE = "AIT-ADS labels.csv attack-phase windows (zenodo 8263181)"


class Container:
    """Builds application services from settings. One instance per CLI command."""

    def __init__(self, settings: Settings) -> None:
        """Keep the settings; everything else is built lazily."""
        self._settings = settings
        self._http_clients: list[httpx.Client] = []

    def __enter__(self) -> Self:
        """Use the container as a context manager so clients are closed."""
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """Close HTTP clients created by the container."""
        for client in self._http_clients:
            client.close()
        self._http_clients.clear()

    @property
    def settings(self) -> Settings:
        """The active settings."""
        return self._settings

    # ---------------------------------------------------------------- shared adapters
    @cached_property
    def ait_config(self) -> AitConfig:
        """The AIT dataset configuration."""
        return load_ait_config(self._settings.paths.datasets_config)

    @cached_property
    def ait_layout(self) -> AitLayout:
        """On-disk layout of AIT files."""
        return AitLayout(self._settings.paths.raw_dir)

    @cached_property
    def catalog(self) -> ScenarioCatalog:
        """Scenario catalogue."""
        return AitScenarioCatalog(self.ait_config, self.ait_layout)

    @cached_property
    def index_names(self) -> IndexNames:
        """Index naming with the configured prefix."""
        return IndexNames(self._settings.opensearch.index_prefix)

    @cached_property
    def gateway(self) -> OpenSearchGateway:
        """OpenSearch gateway."""
        config = self._settings.opensearch
        return OpenSearchGateway(build_client(config.url, config.request_timeout_seconds))

    @cached_property
    def alert_store(self) -> OpenSearchAlertStore:
        """The SIEM's alert index (writer and source)."""
        return OpenSearchAlertStore(self.gateway, self.index_names)

    @cached_property
    def coverage_inspector(self) -> CoverageInspector:
        """Coverage inspector over the telemetry indices."""
        bucket = timedelta(minutes=self._settings.coverage.bucket_minutes)
        return OpenSearchCoverageInspector(self.gateway, self.index_names, bucket)

    @cached_property
    def telemetry_query(self) -> TelemetryQuery:
        """Coverage-aware telemetry search (the agents' Phase 2 entry point)."""
        return OpenSearchTelemetryQuery(self.gateway, self.index_names, self.coverage_inspector)

    @cached_property
    def parser_registry(self) -> ParserRegistry:
        """Registry populated from the AIT parser table."""
        registry = ParserRegistry()
        for pattern, parser in ait_parser_table():
            registry.register(pattern, parser)
        return registry

    def loaded_scenarios(self) -> tuple[str, ...]:
        """Configured scenarios whose alert index exists in the SIEM."""
        return tuple(
            name
            for name in self.catalog.names()
            if self.gateway.index_exists(self.index_names.alerts(name))
        )

    def file_alert_sources(self) -> Sequence[AlertSource]:
        """AIT-ADS alert readers selected by `alert_sources` (ADR 0005)."""
        builders: dict[str, Callable[[], AlertSource]] = {
            "wazuh": lambda: AitWazuhAlertSource(self.ait_config, self.ait_layout),
            "aminer": lambda: AitAminerAlertSource(self.ait_config, self.ait_layout),
        }
        return [builders[name]() for name in self.ait_config.alert_sources]

    # ---------------------------------------------------------------- use cases
    def environment_service(self) -> EnvironmentCheckService:
        """Tool probes."""
        return EnvironmentCheckService(default_probes())

    def lab_service(self) -> LabService:
        """Docker Compose lab."""
        return LabService(ComposeLabController(self._settings.paths.compose_file))

    def download_service(self, progress: ProgressSink) -> DatasetDownloadService:
        """Resumable, verified downloads within the size budget."""
        client = httpx.Client(follow_redirects=True, timeout=httpx.Timeout(60.0, read=300.0))
        self._http_clients.append(client)
        provider = AitDatasetProvider(self.ait_config, self.ait_layout, client, progress)
        budget = int(self._settings.downloads.budget_gb * GIGABYTE)
        return DatasetDownloadService(provider, budget)

    def telemetry_ingestion_service(self, progress: ProgressSink) -> TelemetryIngestionService:
        """Log parsing and bulk indexing, resumable per file."""
        return TelemetryIngestionService(
            files=AitLogFileSource(self.ait_config, self.ait_layout),
            registry=self.parser_registry,
            writer=OpenSearchTelemetryWriter(self.gateway, self.index_names),
            checkpoints=JsonCheckpointStore(self._settings.paths.state_dir),
            progress=progress,
            batch_size=self._settings.opensearch.bulk_batch_size,
        )

    def alert_loading_service(self, progress: ProgressSink) -> AlertLoadingService:
        """Copies AIT-ADS alerts into the SIEM."""
        return AlertLoadingService(self.file_alert_sources(), self.alert_store, progress)

    # ---------------------------------------------------------------- data building (labels)
    def _label_repository(self) -> SqliteGroundTruthRepository:
        return SqliteGroundTruthRepository(self._settings.paths.ground_truth_db)

    def _label_providers(self) -> list[LabelProvider]:
        layout = self.ait_layout
        shared = self.ait_config.shared_artifacts
        available: dict[str, LabelProvider] = {
            EVENT_METHOD: AitEventLabelProvider(
                labels_zip=layout.ads_dir / shared.ait_ads_alert_labels.name,
                alerts_dir=layout.ads_extracted_dir,
                source_note=_ALERT_LABEL_SOURCE,
                time_tolerance_seconds=self._settings.labels.event_time_tolerance_seconds,
            ),
            TIME_METHOD: AitTimeLabelProvider(
                layout.ads_dir / shared.ait_ads_phase_labels.name, _PHASE_LABEL_SOURCE
            ),
        }
        unknown = [m for m in self._settings.labels.methods if m not in available]
        if unknown:
            msg = f"unknown labelling methods: {unknown}; available: {sorted(available)}"
            raise ConfigurationError(msg)
        return [available[method] for method in self._settings.labels.methods]

    def label_build_service(self) -> GroundTruthBuildService:
        """Builds labels from the alert files (not the SIEM) into the label repository."""
        return GroundTruthBuildService(
            self.file_alert_sources(), self._label_providers(), self._label_repository()
        )

    def data_report_service(self) -> DataReportService:
        """Data report over the SIEM's alerts and the stored labels."""
        return DataReportService(
            catalog=self.catalog,
            alerts=self.alert_store,
            labels=self._label_repository(),
            writer=MarkdownDataReportWriter(self._settings.paths.data_report),
            methods=self._settings.labels.methods,
            now=lambda: datetime.now(UTC),
        )

    def _split_store(self) -> FileSplitStore:
        paths = self._settings.paths
        return FileSplitStore(paths.splits_config, paths.splits_manifest, paths.splits_lock)

    def split_freeze_service(self) -> SplitFreezeService:
        """Freezes splits; uses labels to stratify the dev sample."""
        return SplitFreezeService(
            self._split_store(), self.catalog, self.alert_store, self._label_repository()
        )

    def split_guard(self) -> SplitGuard:
        """Checks frozen splits (used by Phase 2 and 3 entry points)."""
        return SplitGuard(self._split_store())
