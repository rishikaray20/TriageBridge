"""Use cases that load telemetry and alerts into the SIEM."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field

from triagebench.application.parsing import ParserRegistry
from triagebench.domain.alert import Alert
from triagebench.domain.ids import telemetry_event_id
from triagebench.domain.provenance import Provenance
from triagebench.domain.scenario import Scenario
from triagebench.domain.telemetry import TelemetryEvent
from triagebench.ports.alerts import AlertSource, AlertWriter
from triagebench.ports.system import CheckpointStore, ProgressSink
from triagebench.ports.telemetry import (
    LogFile,
    LogFileSource,
    LogParser,
    ParseContext,
    SkippedLine,
    TelemetryWriter,
)

_HOST_LOG_MARKER = "/logs/"


def host_log_path(relative_path: str) -> str:
    """Return the part of a scenario-relative path below `<host>/logs/`.

    This is the key used for parser selection, e.g. `apache2/access.log.1`.
    """
    _, marker, tail = relative_path.partition(_HOST_LOG_MARKER)
    return tail if marker else relative_path


@dataclass(slots=True)
class FileStats:
    """Counters for one log file."""

    lines: int = 0
    events: int = 0
    skipped: int = 0
    unparsed: int = 0
    out_of_window: int = 0


@dataclass(slots=True)
class IngestReport:
    """What a telemetry ingestion run did."""

    scenario: str
    files_ingested: int = 0
    files_resumed: int = 0
    files_without_parser: list[str] = field(default_factory=list)
    lines: int = 0
    events: int = 0
    skipped: int = 0
    unparsed: int = 0
    out_of_window: int = 0
    failed_writes: int = 0
    events_by_dataset: Counter[str] = field(default_factory=Counter)

    def add(self, stats: FileStats, dataset: str) -> None:
        """Fold one file's counters into the run totals."""
        self.files_ingested += 1
        self.lines += stats.lines
        self.events += stats.events
        self.skipped += stats.skipped
        self.unparsed += stats.unparsed
        self.out_of_window += stats.out_of_window
        self.events_by_dataset[dataset] += stats.events


class TelemetryIngestionService:
    """Parses a scenario's log files and writes normalised events, resumably."""

    CHECKPOINT_NAMESPACE = "telemetry"

    def __init__(
        self,
        files: LogFileSource,
        registry: ParserRegistry,
        writer: TelemetryWriter,
        checkpoints: CheckpointStore,
        progress: ProgressSink,
        batch_size: int = 2000,
    ) -> None:
        """Wire the collaborators; `batch_size` is events per bulk request."""
        self._files = files
        self._registry = registry
        self._writer = writer
        self._checkpoints = checkpoints
        self._progress = progress
        self._batch_size = batch_size

    def ingest(self, scenario: Scenario, *, restart: bool = False) -> IngestReport:
        """Ingest every log file of `scenario`; skip files finished in an earlier run."""
        namespace = f"{self.CHECKPOINT_NAMESPACE}:{scenario.name}"
        if restart:
            self._checkpoints.reset(namespace)
        self._writer.prepare(scenario)
        report = IngestReport(scenario=scenario.name)
        for log_file in self._files.list_log_files(scenario):
            parser = self._registry.resolve(host_log_path(log_file.relative_path))
            if parser is None:
                report.files_without_parser.append(log_file.relative_path)
            elif self._checkpoints.is_done(namespace, log_file.relative_path):
                report.files_resumed += 1
            else:
                stats = self._ingest_file(scenario, log_file, parser, report)
                report.add(stats, parser.dataset.value)
                self._checkpoints.mark_done(namespace, log_file.relative_path)
                self._progress.update("telemetry events", report.events)
        self._writer.finalize(scenario)
        return report

    def _ingest_file(
        self, scenario: Scenario, log_file: LogFile, parser: LogParser, report: IngestReport
    ) -> FileStats:
        stats = FileStats()
        batch: list[TelemetryEvent] = []
        for event in self._events(scenario, log_file, parser, stats):
            batch.append(event)
            if len(batch) >= self._batch_size:
                report.failed_writes += self._writer.write_events(scenario, batch).failed
                batch.clear()
        if batch:
            report.failed_writes += self._writer.write_events(scenario, batch).failed
        return stats

    def _events(
        self, scenario: Scenario, log_file: LogFile, parser: LogParser, stats: FileStats
    ) -> Iterator[TelemetryEvent]:
        context = ParseContext(host=log_file.host, scenario_window=scenario.window)
        for line_number, line in self._files.read_lines(scenario, log_file):
            stats.lines += 1
            if not line.strip():
                continue
            parsed = parser.parse(line, context)
            if parsed is None:
                stats.unparsed += 1
                continue
            if isinstance(parsed, SkippedLine):
                stats.skipped += 1
                continue
            if not scenario.window.contains(parsed.timestamp):
                stats.out_of_window += 1
                continue
            stats.events += 1
            yield TelemetryEvent(
                event_id=telemetry_event_id(scenario.name, log_file.relative_path, line_number),
                timestamp=parsed.timestamp,
                scenario_id=scenario.name,
                dataset=parser.dataset,
                host=log_file.host,
                message=parsed.message,
                fields=parsed.fields,
                provenance=Provenance(
                    dataset=log_file.dataset_name,
                    dataset_version=log_file.dataset_version,
                    file=log_file.relative_path,
                    line_number=line_number,
                ),
            )


@dataclass(frozen=True, slots=True)
class AlertLoadReport:
    """How many alerts each source contributed."""

    scenario: str
    written: int
    by_source_system: dict[str, int]


class AlertLoadingService:
    """Copies alerts from one or more sources into the SIEM's alert index."""

    def __init__(
        self, sources: Sequence[AlertSource], writer: AlertWriter, progress: ProgressSink
    ) -> None:
        """Wire the configured alert sources and the writer."""
        self._sources = sources
        self._writer = writer
        self._progress = progress

    def load(self, scenario: Scenario) -> AlertLoadReport:
        """Load every alert of `scenario` from every configured source."""
        written = 0
        by_system: Counter[str] = Counter()
        for source in self._sources:
            written += self._writer.write_alerts(
                scenario, _counted(source.iter_alerts(scenario), by_system)
            )
            self._progress.update("alerts", written)
        return AlertLoadReport(scenario.name, written, dict(by_system))


def _counted(alerts: Iterator[Alert], counter: Counter[str]) -> Iterator[Alert]:
    """Stream alerts to the writer while counting them by source system."""
    for alert in alerts:
        counter[alert.source_system.value] += 1
        yield alert
