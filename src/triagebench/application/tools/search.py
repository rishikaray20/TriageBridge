"""`search_events` and `count_events`: filtered telemetry search and aggregate counts."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from triagebench.application.tools.base import echo_of
from triagebench.application.tools.common import (
    EventFilterArguments,
    Rendering,
    TelemetryTool,
    choose_sources,
    no_data_result,
    query_to_tool_result,
    verified,
)
from triagebench.application.tools.render import empty_text, fit_lines, window_text
from triagebench.domain.investigation import InvestigationContext, ToolResult
from triagebench.domain.query import MAX_QUERY_LIMIT, CountResult, QueryStatus, TelemetryQuerySpec
from triagebench.domain.time import TimeWindow

# Fields `count_events` may count by (keyword, ip or numeric fields of the index).
CountField = Literal[
    "event.dataset",
    "event.action",
    "event.outcome",
    "host.name",
    "user.name",
    "source.ip",
    "destination.ip",
    "destination.port",
    "process.name",
    "url.domain",
    "url.original",
    "http.response.status_code",
    "dns.question.name",
    "rule.name",
]


class SearchEventsArguments(EventFilterArguments):
    """Arguments of `search_events`."""

    limit: int | None = Field(
        default=None, ge=1, le=MAX_QUERY_LIMIT, description="Maximum rows to show."
    )
    newest_first: bool = Field(default=False, description="Show the latest events first.")


class CountEventsArguments(EventFilterArguments):
    """Arguments of `count_events`."""

    field: CountField = Field(description="Field whose values are counted.")
    top: int | None = Field(
        default=None, ge=1, le=MAX_QUERY_LIMIT, description="Number of top values to show."
    )


class SearchEventsTool(TelemetryTool[SearchEventsArguments]):
    """Find telemetry events by host, user, IP, process and message words."""

    name = "search_events"
    description = (
        "Search log events (telemetry) in a time window, filtered by host, user, ip "
        "(source or destination), process name and words in the message. Returns one line "
        "per event. Narrow the log sources with sources=[...] (a list, e.g. "
        '["apache.access"]). An empty result states whether the searched sources had '
        "complete coverage, i.e. whether the absence of events is meaningful."
    )
    input_model = SearchEventsArguments

    def _execute(
        self, arguments: SearchEventsArguments, context: InvestigationContext, window: TimeWindow
    ) -> ToolResult:
        rows = self._rows(arguments.limit)
        choice = choose_sources(self._coverage, context, window, arguments.host, arguments.sources)
        echo = echo_of(arguments, window, limit=rows, sources=[s.value for s in choice.sources])
        if not choice.sources and choice.report is not None:
            return no_data_result(self.name, choice.report, arguments.host, echo)
        spec = TelemetryQuerySpec(
            scenario_id=context.scenario_id,
            window=window,
            sources=choice.sources,
            filters=arguments.field_filters(),
            any_of=arguments.ip_group(),
            host=arguments.host,
            limit=rows,
            text=arguments.text,
            newest_first=arguments.newest_first,
        )
        header = f"search_events in {window_text(window)}{choice.note}"
        rendering = Rendering(self.name, header, self._max_chars, echo)
        return query_to_tool_result(self._telemetry.search(spec), rendering)


class CountEventsTool(TelemetryTool[CountEventsArguments]):
    """Count matching events by the values of one field."""

    name = "count_events"
    description = (
        "Count log events in a time window by the values of one field (e.g. event.action, "
        "source.ip, user.name), with the same filters as search_events. `field` is "
        "required. Shows the most frequent values. Zero counts state whether coverage was "
        "complete."
    )
    input_model = CountEventsArguments

    def _execute(
        self, arguments: CountEventsArguments, context: InvestigationContext, window: TimeWindow
    ) -> ToolResult:
        top = self._rows(arguments.top)
        choice = choose_sources(self._coverage, context, window, arguments.host, arguments.sources)
        echo = echo_of(arguments, window, top=top, sources=[s.value for s in choice.sources])
        if not choice.sources and choice.report is not None:
            return no_data_result(self.name, choice.report, arguments.host, echo)
        spec = TelemetryQuerySpec(
            scenario_id=context.scenario_id,
            window=window,
            sources=choice.sources,
            filters=arguments.field_filters(),
            any_of=arguments.ip_group(),
            host=arguments.host,
            text=arguments.text,
        )
        result = self._telemetry.count_by(spec, arguments.field, top)
        header = f"count_events by {arguments.field} in {window_text(window)}{choice.note}"
        return self._render(result, header, echo)

    def _render(self, result: CountResult, header: str, echo: dict[str, object]) -> ToolResult:
        spec = result.query
        if result.status is QueryStatus.HIT:
            shown_total = sum(bucket.count for bucket in result.buckets)
            lines = [f"  {bucket.value}: {bucket.count}" for bucket in result.buckets]
            other = result.total - shown_total
            if other > 0:
                lines.append(f"  (all other values: {other})")
            text, shown = fit_lines(
                f"{header}: {result.total} matching events", lines, self._max_chars
            )
            return ToolResult(
                tool=self.name,
                status=QueryStatus.HIT,
                text=text,
                row_count=result.total,
                truncated=other > 0 or shown < len(lines),
                query_echo=echo,
                window=spec.window,
                host=spec.host,
                sources=spec.sources,
            )
        if result.status.is_empty and result.coverage is not None:
            return ToolResult(
                tool=self.name,
                status=result.status,
                text=f"{header}: " + empty_text(result.coverage, spec.host),
                query_echo=echo,
                window=spec.window,
                host=spec.host,
                sources=spec.sources,
                coverage_verified=tuple(s for s in verified(result.coverage) if s in spec.sources),
            )
        return ToolResult(
            tool=self.name,
            status=result.status,
            detail=result.detail,
            query_echo=echo,
            text=f"{header}: {result.status.value.upper()}: {result.detail}",
            window=spec.window,
            host=spec.host,
        )
