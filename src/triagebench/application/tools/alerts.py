"""`related_alerts`: other alerts in the window, from the SIEM alert index.

The alert index holds detector output only; labels never reach it (ADR 0009). The alert
under investigation is excluded. "No other alerts" is reported as EMPTY_NO_COVERAGE: detector
silence is not telemetry coverage, so it cannot serve as negative evidence.
"""

from __future__ import annotations

from pydantic import Field

from triagebench.application.tools.base import BaseTool, ToolArguments, echo_of
from triagebench.application.tools.render import alert_line, fit_lines, window_text
from triagebench.domain.alert import Alert
from triagebench.domain.investigation import InvestigationContext, ToolResult
from triagebench.domain.query import MAX_QUERY_LIMIT, QueryStatus
from triagebench.domain.time import TimeWindow
from triagebench.ports.alerts import AlertSearch, AlertSearchResult

NO_ALERTS_NOTE = (
    "Detectors only alert on what their rules cover, so this is not evidence that nothing happened."
)


class RelatedAlertsArguments(ToolArguments):
    """Host (default: the alert's), all hosts, words in the rule description, limit."""

    host: str | None = Field(default=None, description="Host name (default: the alert host).")
    all_hosts: bool = Field(default=False, description="Search alerts on every host.")
    text: str | None = Field(
        default=None, min_length=1, description="Words that must occur in the rule description."
    )
    limit: int | None = Field(default=None, ge=1, le=MAX_QUERY_LIMIT, description="Max rows.")


class RelatedAlertsTool(BaseTool[RelatedAlertsArguments]):
    """Other alerts on the same host (or all hosts) in the window."""

    name = "related_alerts"
    description = (
        "List other detector alerts in a time window on the alert's host (or another host, "
        "or all hosts), optionally only those whose rule description contains given words. "
        "The alert under investigation is excluded. There is no sources argument."
    )
    input_model = RelatedAlertsArguments

    def __init__(self, alerts: AlertSearch, max_rows: int, max_chars: int) -> None:
        """Wire the alert search port and the budgets."""
        super().__init__(max_chars)
        self._alerts = alerts
        self._max_rows = max_rows

    def _execute(
        self, arguments: RelatedAlertsArguments, context: InvestigationContext, window: TimeWindow
    ) -> ToolResult:
        rows = min(arguments.limit or self._max_rows, self._max_rows)
        host = None if arguments.all_hosts else (arguments.host or context.alert.host.name)
        found = self._alerts.search_alerts(
            context.scenario_id, window, host=host, text=arguments.text, limit=rows + 1
        )
        others, total = _without_self(found, context.alert, window, host)
        others = others[:rows]
        echo = echo_of(arguments, window, limit=rows, host=host)
        where = f"host {host}" if host else "all hosts"
        header = f"related_alerts on {where} in {window_text(window)}"
        if total == 0:
            text = f"{header}: no other alerts. {NO_ALERTS_NOTE}"
            return ToolResult(
                tool=self.name,
                status=QueryStatus.EMPTY_NO_COVERAGE,
                text=text,
                query_echo=echo,
                window=window,
                host=host,
            )
        header += f": {total} other alerts, showing {len(others)}"
        text, shown = fit_lines(header, [alert_line(a) for a in others], self._max_chars)
        return ToolResult(
            tool=self.name,
            status=QueryStatus.HIT,
            text=text,
            row_count=total,
            truncated=shown < total,
            query_echo=echo,
            window=window,
            host=host,
        )


def _without_self(
    found: AlertSearchResult, alert: Alert, window: TimeWindow, host: str | None
) -> tuple[tuple[Alert, ...], int]:
    """Drop the investigated alert and correct the total.

    If the alert is not on the returned page but could be among the remaining matches
    (its time and host match and the page is incomplete), it is assumed to be there.
    """
    others = tuple(a for a in found.alerts if a.id != alert.id)
    on_page = len(others) < len(found.alerts)
    could_match = window.contains(alert.timestamp) and host in {None, alert.host.name}
    beyond_page = found.total > len(found.alerts) and could_match
    total = found.total - (1 if on_page or beyond_page else 0)
    return others, max(total, len(others))
