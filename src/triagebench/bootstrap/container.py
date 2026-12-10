"""The composition root: the only place where concrete adapters are constructed and wired.

Interfaces (the CLI) ask the container for application services; they never import
adapters. Ground-truth adapters are wired only by the data-building factories below
(`label_build_service`, `data_report_service`, `split_freeze_service`), as ADR 0006 requires.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from functools import cached_property
from pathlib import Path
from types import TracebackType
from typing import Self

import httpx

from triagebench.adapters.assets.directory import YamlAssetDirectory
from triagebench.adapters.classifier.lightgbm_store import LightGbmModelStore, LightGbmTrainer
from triagebench.adapters.config.checklists import load_checklist
from triagebench.adapters.config.experiments import load_experiment
from triagebench.adapters.config.reports import load_report_defaults
from triagebench.adapters.config.strategies import load_strategy_specs
from triagebench.adapters.datasets.ait.alerts import AitAminerAlertSource, AitWazuhAlertSource
from triagebench.adapters.datasets.ait.catalog import AitScenarioCatalog
from triagebench.adapters.datasets.ait.config import AitConfig, load_ait_config
from triagebench.adapters.datasets.ait.layout import AitLayout
from triagebench.adapters.datasets.ait.log_files import AitLogFileSource
from triagebench.adapters.datasets.ait.parsers import ait_parser_table
from triagebench.adapters.datasets.ait.provider import AitDatasetProvider
from triagebench.adapters.environment.probe import ProbeSources, ProcessEnvironmentProbe
from triagebench.adapters.ground_truth.ait_labels import (
    EVENT_METHOD,
    TIME_METHOD,
    AitEventLabelProvider,
    AitTimeLabelProvider,
)
from triagebench.adapters.ground_truth.sqlite_repository import SqliteGroundTruthRepository
from triagebench.adapters.ledger.jsonl import JsonlLedgerFactory, JsonlLedgerReader
from triagebench.adapters.llm.cache import CachedChatModel
from triagebench.adapters.llm.models_config import (
    ModelRegistry,
    build_chat_model,
    load_model_registry,
)
from triagebench.adapters.opensearch.alerts import OpenSearchAlertStore
from triagebench.adapters.opensearch.coverage import OpenSearchCoverageInspector
from triagebench.adapters.opensearch.gateway import OpenSearchGateway, build_client
from triagebench.adapters.opensearch.mappings import IndexNames
from triagebench.adapters.opensearch.telemetry import (
    OpenSearchTelemetryQuery,
    OpenSearchTelemetryWriter,
)
from triagebench.adapters.prompts.jinja import JinjaPromptRenderer
from triagebench.adapters.reporting.matplotlib_figures import MatplotlibFigureWriter
from triagebench.adapters.results.duckdb_store import DuckDbResultsStore
from triagebench.adapters.results.lock_file import JsonLockStore
from triagebench.adapters.samples.frozen import FrozenAlertSets
from triagebench.adapters.storage.checkpoints import JsonCheckpointStore
from triagebench.adapters.storage.markdown_report import MarkdownDataReportWriter
from triagebench.adapters.storage.splits import FileSplitStore
from triagebench.adapters.system.compose_lab import ComposeLabController
from triagebench.adapters.system.tools import default_probes
from triagebench.application.datasets import GIGABYTE, DatasetDownloadService
from triagebench.application.doctor import EnvironmentDoctor
from triagebench.application.environment import EnvironmentCheckService
from triagebench.application.experiments.builder import RegistryStrategyBuilder
from triagebench.application.experiments.estimate import ExperimentPlanner
from triagebench.application.experiments.forecast import CacheForecast
from triagebench.application.experiments.lock import TestLockService
from triagebench.application.experiments.runner import ExperimentPorts, ExperimentRunner
from triagebench.application.experiments.spec import Experiment
from triagebench.application.ingestion import AlertLoadingService, TelemetryIngestionService
from triagebench.application.lab import LabService
from triagebench.application.labels import GroundTruthBuildService
from triagebench.application.parsing import ParserRegistry
from triagebench.application.reporting import DataReportService
from triagebench.application.runs import RunEnvironment, TriageRunService
from triagebench.application.splits import SplitFreezeService, SplitGuard
from triagebench.application.strategies.classical.factories import (
    CLASSICAL_KINDS,
    ClassicalDeps,
    register_classical_strategies,
    severity_k_from,
)
from triagebench.application.strategies.llm_factory import LlmStrategyDeps, register_llm_strategies
from triagebench.application.strategies.registry import StrategyRegistry
from triagebench.application.tools.defaults import default_tools
from triagebench.application.tools.normalize import ArgumentNormalizer
from triagebench.application.tools.registry import ToolRegistry
from triagebench.bootstrap.doctor import build_doctor
from triagebench.bootstrap.settings import DEFAULT_CONFIG_FILE, Settings
from triagebench.domain.errors import ConfigurationError
from triagebench.domain.investigation import TimeHorizon
from triagebench.domain.telemetry import EventDataset
from triagebench.evaluation.baselines import BaselineTrainingService
from triagebench.evaluation.error_analysis import FalseDismissalAnalyzer
from triagebench.evaluation.service import EvaluationService
from triagebench.evaluation.test_sample import TestSampleBuilder
from triagebench.ports.alerts import AlertSource
from triagebench.ports.datasets import ScenarioCatalog
from triagebench.ports.experiments import ResultsStore
from triagebench.ports.ground_truth import LabelProvider
from triagebench.ports.ledger import LedgerReader
from triagebench.ports.llm import ChatModel
from triagebench.ports.reporting import FigureWriter, ReportDefaults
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
        self._chat_models: dict[str, CachedChatModel] = {}
        self._strategy_registries: dict[bool, StrategyRegistry] = {}
        self._results_stores: list[DuckDbResultsStore] = []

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
        for model in self._chat_models.values():
            model.close()
        self._chat_models.clear()
        for store in self._results_stores:
            store.close()
        self._results_stores.clear()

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
        coverage = self._settings.coverage
        bucket = timedelta(minutes=coverage.bucket_minutes)
        quiet = {
            EventDataset(source): timedelta(minutes=minutes)
            for source, minutes in coverage.quiet_tolerance_minutes.items()
        }
        return OpenSearchCoverageInspector(self.gateway, self.index_names, bucket, quiet)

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

    def chat_model_names(self) -> tuple[str, ...]:
        """Every configured chat model (`config/models.yaml`)."""
        return self.model_registry.names()

    def environment_doctor(self) -> EnvironmentDoctor:
        """Preconditions for timed LLM runs (ADR 0024)."""
        return build_doctor(self._settings, self._pooled_client)

    def _pooled_client(self, base_url: str) -> httpx.Client:
        client = httpx.Client(base_url=base_url)
        self._http_clients.append(client)
        return client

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

    # ---------------------------------------------------------------- classical baselines
    @cached_property
    def classifier_store(self) -> LightGbmModelStore:
        """Persisted LightGBM baselines, addressed by content hash (ADR 0016)."""
        return LightGbmModelStore(self._settings.paths.baselines_dir, lambda: datetime.now(UTC))

    def baseline_training_service(self) -> BaselineTrainingService:
        """Trains the GBDT and tunes severity k on dev scenarios (reads labels)."""
        return BaselineTrainingService(
            catalog=self.catalog,
            alerts=self.alert_store,
            labels=self._label_repository(),
            guard=self.split_guard(),
            trainer=LightGbmTrainer(),
            store=self.classifier_store,
        )

    # ---------------------------------------------------------------- agents (Phase 2)
    @cached_property
    def model_registry(self) -> ModelRegistry:
        """Candidate models from `config/models.yaml`."""
        return load_model_registry(self._settings.paths.models_config)

    def chat_model(self, name: str) -> ChatModel:
        """The configured model behind the response cache (one instance per name)."""
        return self._cached_model(name)

    def _cached_model(self, name: str) -> CachedChatModel:
        if name not in self._chat_models:
            inner = build_chat_model(self.model_registry.get(name), self._settings.llm)
            self._chat_models[name] = CachedChatModel(
                inner, self._settings.paths.llm_cache, enabled=self._settings.llm.cache_enabled
            )
        return self._chat_models[name]

    @cached_property
    def horizon(self) -> TimeHorizon:
        """Tool time horizon (ADR 0012)."""
        config = self._settings.investigation
        return TimeHorizon(
            timedelta(hours=config.look_back_hours), timedelta(hours=config.look_ahead_hours)
        )

    @property
    def tool_registry(self) -> ToolRegistry:
        """The investigation tools, argument repair as configured (ADR 0017)."""
        return self.tools(lenient=self._settings.investigation.lenient_arguments)

    def tools(self, *, lenient: bool) -> ToolRegistry:
        """The investigation tools over the SIEM and the asset directory."""
        catalog = self.catalog
        assets = YamlAssetDirectory.from_file(
            self._settings.paths.assets_config, hosts_of=lambda name: catalog.get(name).hosts
        )
        config = self._settings.investigation
        tools = default_tools(
            self.telemetry_query,
            self.coverage_inspector,
            self.alert_store,
            assets,
            config.max_rows,
            config.max_result_chars,
        )
        return ToolRegistry(tools, ArgumentNormalizer() if lenient else None)

    @property
    def strategy_registry(self) -> StrategyRegistry:
        """Configured strategies, tool arguments repaired as configured (ADR 0017)."""
        return self.strategies(lenient=self._settings.investigation.lenient_arguments)

    def strategies(self, *, lenient: bool) -> StrategyRegistry:
        """Configured strategies with LLM and classical factories (one registry per mode)."""
        if lenient not in self._strategy_registries:
            self._strategy_registries[lenient] = self._build_strategies(self.tools(lenient=lenient))
        return self._strategy_registries[lenient]

    def _build_strategies(self, tools: ToolRegistry) -> StrategyRegistry:
        paths = self._settings.paths
        registry = StrategyRegistry(load_strategy_specs(paths.strategies_config))
        llm_deps = LlmStrategyDeps(
            chat_model=self.chat_model,
            tools=tools,
            renderer=JinjaPromptRenderer(paths.prompts_dir),
            checklist=load_checklist(paths.checklists_config, known_tools=tools.names),
            params=self.model_registry.default().params,
            clock=time.monotonic,
            wall_clock=lambda: datetime.now(UTC),
        )
        register_llm_strategies(registry, llm_deps)
        store = self.classifier_store
        register_classical_strategies(
            registry,
            ClassicalDeps(
                alert_search=self.alert_store,
                load_classifier=store.load,
                severity_k=lambda: severity_k_from(store.load("latest")),
                now=lambda: datetime.now(UTC),
            ),
        )
        return registry

    def triage_run_service(self) -> TriageRunService:
        """Runs strategies on dev alerts and writes one ledger per run."""
        return TriageRunService(
            self.strategy_registry.build,
            self.alert_store,
            self.split_guard(),
            JsonlLedgerFactory(self._settings.paths.runs_dir),
            RunEnvironment(self.horizon, lambda: datetime.now(UTC), _triage_run_id),
        )

    def ledger_reader(self) -> LedgerReader:
        """Reads and verifies run ledgers."""
        return JsonlLedgerReader()

    # ------------------------------------------------------------ Phase 3 experiments

    def experiment(self, spec: Path) -> Experiment:
        """Load and validate an experiment spec (`experiments/*.yaml`)."""
        return load_experiment(spec)

    def report_defaults(self) -> Mapping[str, ReportDefaults]:
        """Per-experiment report settings by experiment name (`config/reports.yaml`)."""
        return load_report_defaults(self._settings.paths.reports_config)

    def figure_writer(self) -> FigureWriter:
        """Draws report figures as PDF and PNG (matplotlib, ADR 0026)."""
        return MatplotlibFigureWriter()

    def results_store(self) -> DuckDbResultsStore:
        """The DuckDB results store (closed with the container; one writer process)."""
        store = DuckDbResultsStore(self._settings.paths.results_db)
        self._results_stores.append(store)
        return store

    def alert_sets(self) -> FrozenAlertSets:
        """Frozen dev sample and pre-registered test sample (ids only)."""
        return FrozenAlertSets(self.split_guard(), self._settings.paths.test_sample)

    def test_scenarios(self) -> tuple[str, ...]:
        """Test scenarios of the verified frozen splits."""
        return self.split_guard().verify().test_scenarios

    def test_sample_builder(self) -> TestSampleBuilder:
        """Label-aware stratified test-sample builder (ADR 0019; reads test labels)."""
        return TestSampleBuilder(self._label_repository(), self.alert_store, self.catalog)

    def environment_probe(self) -> ProcessEnvironmentProbe:
        """Git, lock file, model digests, prompt, config and split hashes (ADR 0018)."""
        paths = self._settings.paths
        sources = ProbeSources(
            repo_root=Path.cwd(),
            prompts_dir=paths.prompts_dir,
            config_paths=(
                paths.strategies_config,
                paths.checklists_config,
                paths.models_config,
                paths.assets_config,
                DEFAULT_CONFIG_FILE,
            ),
            environment_doc=paths.environment_doc,
        )
        guard = self.split_guard()
        return ProcessEnvironmentProbe(
            sources,
            self._model_digests,
            lambda: guard.verify().content_hash(),
            extra_hashes=lambda: {"toolset": self.tool_registry.fingerprint()},
        )

    def cache_forecast(self, results: ResultsStore, experiment: Experiment) -> CacheForecast:
        """Which pending pairs the response cache will answer (ADR 0021)."""
        return CacheForecast(results, self.environment_probe().capture(experiment.models_used()))

    def _model_digests(self, models: Sequence[str]) -> Mapping[str, str]:
        known = set(self.model_registry.names())
        return {name: self._cached_model(name).model_digest() for name in models if name in known}

    def strategy_builder(self) -> RegistryStrategyBuilder:
        """Strategy variants; the `lenient_arguments` flag picks the tool wiring."""
        return RegistryStrategyBuilder(
            lambda lenient: self.strategies(lenient=lenient), CLASSICAL_KINDS
        )

    def experiment_runner(self, results: ResultsStore) -> ExperimentRunner:
        """The resumable experiment runner writing to `results`."""
        ports = ExperimentPorts(
            strategies=self.strategy_builder(),
            alerts=self.alert_store,
            alert_sets=self.alert_sets(),
            results=results,
            ledgers=JsonlLedgerFactory(self._settings.paths.runs_dir),
            probe=self.environment_probe(),
        )
        return ExperimentRunner(
            ports, RunEnvironment(self.horizon, lambda: datetime.now(UTC), _triage_run_id)
        )

    def experiment_planner(self, results: ResultsStore) -> ExperimentPlanner:
        """Work plans and time estimates from stored results."""
        return ExperimentPlanner(self.alert_sets(), results)

    def test_lock_service(self) -> TestLockService:
        """Grants test-split run permissions against `results/<exp>/test.lock`."""
        return TestLockService(
            JsonLockStore(self._settings.paths.results_dir),
            self.environment_probe(),
            self.alert_sets(),
            lambda: datetime.now(UTC),
        )

    def evaluation_service(self) -> EvaluationService:
        """Joins decisions with ground truth (the only label-reading path, ADR 0020)."""
        return EvaluationService(self._label_repository())

    def false_dismissal_analyzer(self) -> FalseDismissalAnalyzer:
        """Builds the false-dismissal error analysis from ledgers."""
        return FalseDismissalAnalyzer(self.runs_ledger_reader())

    def runs_ledger_reader(self) -> LedgerReader:
        """Reads ledgers named by the results store, only inside `paths.runs_dir` (ADR 0025)."""
        return JsonlLedgerReader(self._settings.paths.runs_dir)


def _triage_run_id() -> str:
    """A sortable, file-name-safe run id: UTC time plus a random suffix."""
    return f"{datetime.now(UTC):%Y%m%dT%H%M%SZ}-{uuid.uuid4().hex[:8]}"
