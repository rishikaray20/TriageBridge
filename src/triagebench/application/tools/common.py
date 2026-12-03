"""Helpers shared by the telemetry tools.

Entity filters, source narrowing and the translation of `QueryResult`s into rendered
`ToolResult`s.
"""

from __future__ import annotations

import ipaddress
from collections.abc import Mapping
from dataclasses import dataclass

from pydantic import Field, field_validator

from triagebench.application.tools.base import BaseTool, ToolArguments
from triagebench.application.tools.render import empty_text, event_line, fit_lines
from triagebench.domain.coverage import CoverageReport
from triagebench.domain.investigation import InvestigationContext, ToolResult
from triagebench.domain.query import FieldFilter, QueryResult, QueryStatus
from triagebench.domain.telemetry import EventDataset
from triagebench.domain.time import TimeWindow
from triagebench.ports.telemetry import CoverageInspector, TelemetryQuery

ALL_SOURCES: tuple[EventDataset, ...] = tuple(EventDataset)


class EventFilterArguments(ToolArguments):
    """Entity filters shared by `search_events` and `count_events` (all must match)."""

    host: str | None = Field(default=None, description="Host name (exact), e.g. webserver.")
    user: str | None = Field(default=None, description="User name (exact), e.g. root.")
    ip: str | None = Field(
        default=None, description="IP address; matches source.ip OR destination.ip."
    )
    process: str | None = Field(default=None, description="Process name (exact), e.g. sshd.")
    text: str | None = Field(
        default=None,
        min_length=1,
        description="Words that must all occur in the log message (any order).",
    )
    sources: list[EventDataset] | None = Field(
        default=None,
        min_length=1,
        description="Log sources (event.dataset) to search. Default: all sources; with a "
        "host, all sources that have data for that host in the window.",
    )

    @field_validator("ip")
    @classmethod
    def _valid_ip(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return str(ipaddress.ip_address(value.strip()))

    def field_filters(self) -> tuple[FieldFilter, ...]:
        """Exact filters for user and process."""
        filters: list[FieldFilter] = []
        if self.user is not None:
            filters.append(FieldFilter("user.name", self.user))
        if self.process is not None:
            filters.append(FieldFilter("process.name", self.process))
        return tuple(filters)

    def ip_group(self) -> tuple[FieldFilter, ...]:
        """The OR group for `ip`: source.ip or destination.ip."""
        if self.ip is None:
            return ()
        return (FieldFilter("source.ip", self.ip), FieldFilter("destination.ip", self.ip))


@dataclass(frozen=True, slots=True)
class SourceChoice:
    """Sources to query; `report` is set when they were narrowed by a coverage check."""

    sources: tuple[EventDataset, ...]
    report: CoverageReport | None = None

    @property
    def note(self) -> str:
        """Explains a narrowing, for the rendering."""
        if self.report is None:
            return ""
        return f" (sources with data for this host: {', '.join(s.value for s in self.sources)})"


def choose_sources(
    coverage: CoverageInspector,
    context: InvestigationContext,
    window: TimeWindow,
    host: str | None,
    request: list[EventDataset] | None,
    candidates: tuple[EventDataset, ...] = ALL_SOURCES,
) -> SourceChoice:
    """Requested sources as given; otherwise, for a host, the candidates that have data.

    Narrowing keeps empty results meaningful: a host that never logs to a source would
    otherwise make every search "incomplete coverage".
    """
    if request:
        return SourceChoice(tuple(dict.fromkeys(request)))
    if host is None:
        return SourceChoice(candidates)
    report = coverage.inspect(context.scenario_id, window, candidates, host)
    with_data = tuple(entry.source for entry in report.entries if entry.has_data)
    return SourceChoice(with_data, report)


def no_data_result(
    tool: str, report: CoverageReport, host: str | None, echo: Mapping[str, object]
) -> ToolResult:
    """EMPTY_NO_COVERAGE when no candidate source has any data for the host."""
    return ToolResult(
        tool=tool,
        status=QueryStatus.EMPTY_NO_COVERAGE,
        text=empty_text(report, host),
        query_echo=echo,
        window=report.window,
        host=host,
        sources=tuple(entry.source for entry in report.entries),
    )


def verified(report: CoverageReport) -> tuple[EventDataset, ...]:
    """Sources whose coverage was complete."""
    return tuple(entry.source for entry in report.entries if entry.is_complete)


@dataclass(frozen=True, slots=True)
class Rendering:
    """How to render a query result: tool name, header, budget and the echo."""

    tool: str
    header: str
    max_chars: int
    echo: Mapping[str, object]


def query_to_tool_result(result: QueryResult, rendering: Rendering) -> ToolResult:
    """Translate a `QueryResult` into a rendered `ToolResult` within the budget."""
    spec = result.query
    if result.status is QueryStatus.HIT:
        more = "; more exist, narrow the query" if result.truncated else ""
        header = (
            f"{rendering.header}: {result.row_count} matching events, "
            f"showing {len(result.rows)}{more}"
        )
        lines = [event_line(row) for row in result.rows]
        text, shown = fit_lines(header, lines, rendering.max_chars)
        return ToolResult(
            tool=rendering.tool,
            status=QueryStatus.HIT,
            text=text,
            row_count=result.row_count,
            truncated=result.truncated or shown < len(lines),
            query_echo=rendering.echo,
            window=spec.window,
            host=spec.host,
            sources=spec.sources,
        )
    if result.status.is_empty and result.coverage is not None:
        return ToolResult(
            tool=rendering.tool,
            status=result.status,
            text=f"{rendering.header}: " + empty_text(result.coverage, spec.host),
            query_echo=rendering.echo,
            window=spec.window,
            host=spec.host,
            sources=spec.sources,
            coverage_verified=tuple(s for s in verified(result.coverage) if s in spec.sources),
        )
    return ToolResult(
        tool=rendering.tool,
        status=result.status,
        text=f"{rendering.header}: {result.status.value.upper()}: {result.detail}",
        detail=result.detail,
        query_echo=rendering.echo,
        window=spec.window,
        host=spec.host,
    )


class TelemetryTool[A: ToolArguments](BaseTool[A]):
    """A tool over `TelemetryQuery`, narrowing sources through `CoverageInspector`."""

    def __init__(
        self,
        telemetry: TelemetryQuery,
        coverage: CoverageInspector,
        max_rows: int,
        max_chars: int,
    ) -> None:
        """Wire the ports and the row and text budgets."""
        super().__init__(max_chars)
        self._telemetry = telemetry
        self._coverage = coverage
        self._max_rows = max_rows

    def _rows(self, requested: int | None) -> int:
        """The requested row count, capped at `investigation.max_rows`."""
        return min(requested or self._max_rows, self._max_rows)
