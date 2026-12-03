"""`check_coverage`: which telemetry sources exist for a host and window, and their gaps.

Central to the negative-evidence rule: an empty search proves nothing unless the source was
collecting data for that host during that window. The evidence-sufficiency gate reads
`sources`, `coverage_verified`, `host` and `window` of this tool's results.
"""

from __future__ import annotations

from pydantic import Field

from triagebench.application.tools.base import BaseTool, ToolArguments, echo_of
from triagebench.application.tools.common import ALL_SOURCES, verified
from triagebench.application.tools.render import coverage_lines, fit_lines, window_text
from triagebench.domain.investigation import InvestigationContext, ToolResult
from triagebench.domain.query import QueryStatus
from triagebench.domain.telemetry import EventDataset
from triagebench.domain.time import TimeWindow
from triagebench.ports.telemetry import CoverageInspector


class CheckCoverageArguments(ToolArguments):
    """A host (default: the alert's host) and the sources to check (default: all)."""

    host: str | None = Field(default=None, description="Host name (default: the alert host).")
    sources: list[EventDataset] | None = Field(
        default=None, min_length=1, description="Log sources to check (default: all)."
    )


class CheckCoverageTool(BaseTool[CheckCoverageArguments]):
    """Per-source event counts and gaps for one host and window."""

    name = "check_coverage"
    description = (
        "Check which log sources have data for a host in a time window: event counts, "
        "and gaps (periods without any events). Use it before treating an empty search as "
        "evidence that nothing happened: absence only counts where coverage is complete."
    )
    input_model = CheckCoverageArguments

    def __init__(self, coverage: CoverageInspector, max_chars: int) -> None:
        """Wire the coverage port and the text budget."""
        super().__init__(max_chars)
        self._coverage = coverage

    def _execute(
        self, arguments: CheckCoverageArguments, context: InvestigationContext, window: TimeWindow
    ) -> ToolResult:
        host = arguments.host or context.alert.host.name
        sources = tuple(dict.fromkeys(arguments.sources or ALL_SOURCES))
        report = self._coverage.inspect(context.scenario_id, window, sources, host)
        complete = tuple(s for s in verified(report) if s in sources)
        total = report.total_events
        status = QueryStatus.HIT if total else QueryStatus.EMPTY_NO_COVERAGE
        bucket = int(report.bucket.total_seconds() // 60)
        header = (
            f"check_coverage for host {host} in {window_text(window)} "
            f"(gap = {bucket}-minute bucket without events): {total} events; complete "
            f"coverage: {', '.join(s.value for s in complete) or 'none'}"
        )
        lines = coverage_lines(report)
        text, shown = fit_lines(header, lines, self._max_chars)
        return ToolResult(
            tool=self.name,
            status=status,
            text=text,
            row_count=total,
            truncated=bool(total) and shown < len(lines),
            query_echo=echo_of(arguments, window, host=host, sources=[s.value for s in sources]),
            window=window,
            host=host,
            sources=sources,
            coverage_verified=complete,
        )
