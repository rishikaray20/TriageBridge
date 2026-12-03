"""Ports for raw log files, parsing, and writing and querying telemetry."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol

from triagebench.domain.coverage import CoverageReport
from triagebench.domain.entities import Host
from triagebench.domain.query import CountResult, QueryResult, TelemetryQuerySpec
from triagebench.domain.scenario import Scenario
from triagebench.domain.telemetry import EventDataset, FieldValue, TelemetryEvent
from triagebench.domain.time import TimeWindow


@dataclass(frozen=True, slots=True)
class LogFile:
    """One raw log file of a scenario.

    `relative_path` is relative to the scenario root and uses `/` separators; it is the key
    for parser selection, provenance and checkpoints.
    """

    relative_path: str
    host: Host
    dataset_name: str
    dataset_version: str


@dataclass(frozen=True, slots=True)
class ParseContext:
    """What a parser may need besides the line: the host and the scenario window."""

    host: Host
    scenario_window: TimeWindow


@dataclass(frozen=True, slots=True)
class ParsedLine:
    """A parser's output for one line, before ids and provenance are attached."""

    timestamp: datetime
    message: str
    fields: dict[str, FieldValue] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class SkippedLine:
    """A well-formed line that is deliberately not ingested (e.g. Suricata `stats` records)."""

    reason: str


class LogParser(Protocol):
    """Parses lines of one log format. Pure: no I/O, no state between lines."""

    @property
    def dataset(self) -> EventDataset:
        """The `event.dataset` this parser produces."""
        ...

    def parse(self, line: str, context: ParseContext) -> ParsedLine | SkippedLine | None:
        """Parse one line.

        Returns:
            A `ParsedLine` for an event, a `SkippedLine` for a valid line that is ignored by
            design, or None if the line cannot be parsed.
        """
        ...


class LogFileSource(Protocol):
    """Lists and reads the raw log files of a scenario."""

    def list_log_files(self, scenario: Scenario) -> Iterator[LogFile]:
        """Yield the ingestible log files of `scenario` in a stable order."""
        ...

    def read_lines(self, scenario: Scenario, log_file: LogFile) -> Iterator[tuple[int, str]]:
        """Yield `(1-based line number, line without trailing newline)` pairs."""
        ...


@dataclass(frozen=True, slots=True)
class WriteStats:
    """Outcome of a bulk write."""

    written: int
    failed: int = 0


class TelemetryWriter(Protocol):
    """Stores telemetry events idempotently, keyed by `TelemetryEvent.event_id`."""

    def prepare(self, scenario: Scenario) -> None:
        """Create the scenario's telemetry index if it does not exist."""
        ...

    def write_events(self, scenario: Scenario, events: Iterable[TelemetryEvent]) -> WriteStats:
        """Store `events` of `scenario` and report how many were written."""
        ...

    def finalize(self, scenario: Scenario) -> None:
        """Make everything written so far visible to queries."""
        ...


class TelemetryQuery(Protocol):
    """Answers telemetry searches with a coverage-aware `QueryResult`."""

    def search(self, spec: TelemetryQuerySpec) -> QueryResult:
        """Run `spec`; an empty result always states its coverage."""
        ...

    def count_by(self, spec: TelemetryQuerySpec, field: str, top: int = 10) -> CountResult:
        """Count events matching `spec` by the values of `field` (the `top` most frequent)."""
        ...


class CoverageInspector(Protocol):
    """Reports whether telemetry exists for sources, a host and a window."""

    def inspect(
        self,
        scenario_id: str,
        window: TimeWindow,
        sources: tuple[EventDataset, ...],
        host: str | None = None,
    ) -> CoverageReport:
        """Return per-source event counts and gaps within `window`."""
        ...
