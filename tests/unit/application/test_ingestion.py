from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime, timedelta

import pytest

from tests.builders import DB, T0, WEB, WINDOW, alert, scenario
from tests.fakes import (
    InMemoryAlertSource,
    InMemoryAlertWriter,
    InMemoryCheckpointStore,
    InMemoryLogFileSource,
    InMemoryTelemetryWriter,
    RecordingProgress,
)
from triagebench.application.ingestion import (
    AlertLoadingService,
    TelemetryIngestionService,
    host_log_path,
)
from triagebench.application.parsing import ParserRegistry
from triagebench.domain.alert import Alert, SourceSystem
from triagebench.domain.errors import ConfigurationError
from triagebench.domain.scenario import Scenario
from triagebench.domain.telemetry import EventDataset
from triagebench.ports.telemetry import LogFile, ParseContext, ParsedLine, SkippedLine

pytestmark = pytest.mark.unit


class OffsetParser:
    """Parses `<minutes-after-T0> <text>`; `skip` lines are skipped, `?` lines unparsed."""

    def __init__(self, dataset: EventDataset = EventDataset.AUTH) -> None:
        self._dataset = dataset

    @property
    def dataset(self) -> EventDataset:
        return self._dataset

    def parse(self, line: str, context: ParseContext) -> ParsedLine | SkippedLine | None:  # noqa: ARG002
        head, _, text = line.partition(" ")
        if head == "skip":
            return SkippedLine("stats record")
        if not head.lstrip("-").isdigit():
            return None
        at: datetime = T0 + timedelta(minutes=int(head))
        return ParsedLine(at, text, {"user.name": text})


AUTH = LogFile("gather/web-1/logs/auth.log", WEB, "SYNTH-LDS", "1")
DNS = LogFile("gather/db-1/logs/dnsmasq.log", DB, "SYNTH-LDS", "1")
UNKNOWN = LogFile("gather/db-1/logs/mystery.bin", DB, "SYNTH-LDS", "1")

LINES = {
    AUTH: [
        "1 alice",
        "",
        "skip",
        "?? garbage",
        "-10 before-window",
        f"{60 * 24 * 3} after",
        "2 bob",
    ],
    DNS: ["5 carol"],
    UNKNOWN: ["1 x"],
}


def service(
    writer: InMemoryTelemetryWriter, checkpoints: InMemoryCheckpointStore, batch_size: int = 1
) -> TelemetryIngestionService:
    registry = ParserRegistry()
    registry.register("auth.log*", OffsetParser())
    registry.register("dnsmasq.log*", OffsetParser(EventDataset.DNSMASQ))
    return TelemetryIngestionService(
        InMemoryLogFileSource(LINES), registry, writer, checkpoints, RecordingProgress(), batch_size
    )


class TestRegistry:
    def test_first_match_wins_and_duplicates_are_rejected(self) -> None:
        registry = ParserRegistry()
        first, second = OffsetParser(), OffsetParser(EventDataset.KERNEL)
        registry.register("auth.log*", first)
        registry.register("*.log*", second)
        assert registry.resolve("auth.log.1") is first
        assert registry.resolve("kern.log") is second
        assert registry.resolve("x.bin") is None
        assert registry.patterns == ("auth.log*", "*.log*")
        with pytest.raises(ConfigurationError):
            registry.register("auth.log*", first)

    def test_host_log_path(self) -> None:
        assert host_log_path("gather/web-1/logs/apache2/access.log") == "apache2/access.log"
        assert host_log_path("plain.log") == "plain.log"


class TestTelemetryIngestion:
    def test_counts_every_kind_of_line(self) -> None:
        writer = InMemoryTelemetryWriter()
        report = service(writer, InMemoryCheckpointStore()).ingest(scenario())
        assert report.files_ingested == 2
        assert report.files_without_parser == [UNKNOWN.relative_path]
        assert (report.lines, report.events, report.skipped) == (8, 3, 1)
        assert (report.unparsed, report.out_of_window) == (1, 2)
        assert report.events_by_dataset == {"system.auth": 2, "dnsmasq.log": 1}
        assert (writer.prepared, writer.finalized) == (["lab"], ["lab"])

    def test_events_carry_provenance_and_window(self) -> None:
        writer = InMemoryTelemetryWriter()
        service(writer, InMemoryCheckpointStore(), batch_size=50).ingest(scenario())
        lines = sorted(e.provenance.line_number for e in writer.events.values() if e.host == WEB)
        assert lines == [1, 7]
        assert all(WINDOW.contains(e.timestamp) for e in writer.events.values())

    def test_ids_are_stable_across_runs(self) -> None:
        first, second = InMemoryTelemetryWriter(), InMemoryTelemetryWriter()
        service(first, InMemoryCheckpointStore()).ingest(scenario())
        service(second, InMemoryCheckpointStore()).ingest(scenario())
        assert set(first.events) == set(second.events)

    def test_resume_skips_finished_files_and_restart_redoes_them(self) -> None:
        checkpoints = InMemoryCheckpointStore()
        service(InMemoryTelemetryWriter(), checkpoints).ingest(scenario())
        resumed = service(InMemoryTelemetryWriter(), checkpoints).ingest(scenario())
        assert (resumed.files_resumed, resumed.events) == (2, 0)
        restarted = service(InMemoryTelemetryWriter(), checkpoints).ingest(scenario(), restart=True)
        assert (restarted.files_resumed, restarted.events) == (0, 3)


def test_alert_loading_counts_by_source_system() -> None:
    alerts = [
        alert("a-1"),
        alert("a-2", source=SourceSystem.SURICATA),
        alert("x-1", scenario_id="other"),
    ]
    writer = InMemoryAlertWriter()
    report = AlertLoadingService([InMemoryAlertSource(alerts)], writer, RecordingProgress()).load(
        scenario()
    )
    assert report.written == 2
    assert report.by_source_system == {"wazuh": 1, "suricata": 1}
    assert set(writer.alerts) == {"a-1", "a-2"}


def test_alert_loading_streams_to_the_writer() -> None:
    received: list[str] = []

    class StreamCheckingWriter:
        def write_alerts(self, scenario: Scenario, alerts: Iterable[Alert]) -> int:  # noqa: ARG002
            assert not isinstance(alerts, list | tuple)
            received.extend(a.id for a in alerts)
            return len(received)

    service = AlertLoadingService(
        [InMemoryAlertSource([alert("a-1"), alert("a-2")])],
        StreamCheckingWriter(),
        RecordingProgress(),
    )
    assert service.load(scenario()).written == 2
    assert received == ["a-1", "a-2"]
