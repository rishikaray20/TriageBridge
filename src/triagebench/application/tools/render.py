"""Compact text renderings of tool results for small language models.

One line per event (time, dataset, host, key fields, shortened message), a hard character
budget (`investigation.max_result_chars`), and empty results that always say whether the
searched sources had complete coverage: that distinction is the research point.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta

from triagebench.domain.alert import Alert
from triagebench.domain.coverage import CoverageReport, SourceCoverage
from triagebench.domain.investigation import ToolResult
from triagebench.domain.telemetry import TelemetryEvent
from triagebench.domain.time import TimeWindow

# Fields shown on an event line, in this order (at most _MAX_FIELDS of them).
KEY_FIELDS = (
    "event.action",
    "event.outcome",
    "user.name",
    "user.target.name",
    "source.ip",
    "source.port",
    "destination.ip",
    "destination.port",
    "process.name",
    "process.pid",
    "http.request.method",
    "url.original",
    "http.response.status_code",
    "dns.question.name",
    "rule.name",
)
_MAX_FIELDS = 6
_MESSAGE_CHARS = 140
_VALUE_CHARS = 60
_MAX_GAPS = 3
_CUT = " ...[cut to budget]"


def iso(moment: datetime) -> str:
    """Compact UTC ISO 8601 text, e.g. `2022-01-21T00:02:27Z`."""
    return moment.astimezone(UTC).isoformat().replace("+00:00", "Z")


def window_text(window: TimeWindow) -> str:
    """Render a window as `start .. end`."""
    return f"{iso(window.start)} .. {iso(window.end)}"


def shorten(text: str, limit: int) -> str:
    """Collapse whitespace and cut `text` to `limit` characters with an ellipsis."""
    flat = " ".join(text.split())
    return flat if len(flat) <= limit else flat[: max(limit - 3, 0)] + "..."


def event_line(event: TelemetryEvent) -> str:
    """One line: time, dataset, host, key fields and the shortened message."""
    shown = [
        f"{name}={shorten(str(event.fields[name]), _VALUE_CHARS)}"
        for name in KEY_FIELDS
        if name in event.fields
    ][:_MAX_FIELDS]
    fields = " ".join(shown)
    parts = [iso(event.timestamp), event.dataset.value, event.host.name]
    if fields:
        parts.append(fields)
    return " ".join(parts) + " | " + shorten(event.message, _MESSAGE_CHARS)


def alert_line(alert: Alert) -> str:
    """One line per alert: time, host, rule id and level, description."""
    level = "?" if alert.severity_level is None else str(alert.severity_level)
    description = shorten(alert.rule_description, _MESSAGE_CHARS)
    head = f"{iso(alert.timestamp)} {alert.host.name} rule={alert.rule_id} level={level}"
    return f"{head} | {description}"


def fit_lines(header: str, lines: Sequence[str], max_chars: int) -> tuple[str, int]:
    """Join `header` and as many `lines` as fit in `max_chars`; say how many were left out.

    Returns:
        The text and the number of lines shown.
    """
    kept: list[str] = []
    used = len(header)
    for index, line in enumerate(lines):
        remaining = len(lines) - index - 1
        reserve = len(_omitted(remaining + 1)) + 1 if remaining else 0
        if used + 1 + len(line) + reserve > max_chars:
            break
        kept.append(line)
        used += 1 + len(line)
    left_out = len(lines) - len(kept)
    body = [header, *kept]
    if left_out:
        body.append(_omitted(left_out))
    return clip("\n".join(body), max_chars), len(kept)


def _omitted(count: int) -> str:
    return f"... {count} more rows not shown (output budget); narrow the query to see them"


def clip(text: str, max_chars: int) -> str:
    """Hard cut of `text` to `max_chars`, marking the cut."""
    if len(text) <= max_chars:
        return text
    return text[: max(max_chars - len(_CUT), 0)] + _CUT


def clip_result(result: ToolResult, max_chars: int) -> ToolResult:
    """`result` with its text cut to the budget (a last line of defence)."""
    if len(result.text) <= max_chars:
        return result
    return replace(result, text=clip(result.text, max_chars))


def source_status(entry: SourceCoverage) -> str:
    """`dataset: N events, complete` or the gaps, for one source."""
    if not entry.has_data:
        return f"{entry.source.value}: NO DATA"
    if entry.is_complete:
        return f"{entry.source.value}: {entry.event_count} events, complete"
    gaps = ", ".join(window_text(gap) for gap in entry.gaps[:_MAX_GAPS])
    more = f" (+{len(entry.gaps) - _MAX_GAPS} more)" if len(entry.gaps) > _MAX_GAPS else ""
    return (
        f"{entry.source.value}: {entry.event_count} events, {len(entry.gaps)} gap(s) "
        f"totalling {duration_text(entry.gap_duration)}: {gaps}{more}"
    )


def duration_text(duration: timedelta) -> str:
    """`5 min` below an hour, else hours with one decimal (`21.0 h`)."""
    seconds = duration.total_seconds()
    if seconds < 3600:  # noqa: PLR2004 - one hour
        return f"{round(seconds / 60)} min"
    return f"{seconds / 3600:.1f} h"


def coverage_lines(report: CoverageReport) -> list[str]:
    """One line per source with data; sources without data share one line."""
    lines = [f"  {source_status(entry)}" for entry in report.entries if entry.has_data]
    no_data = [entry.source.value for entry in report.entries if not entry.has_data]
    if no_data:
        lines.append(f"  no data at all from: {', '.join(no_data)}")
    return lines


def empty_text(report: CoverageReport, host: str | None, what: str = "matching events") -> str:
    """Explain an empty result, stating whether coverage was complete."""
    where = f"host {host}" if host else "all hosts"
    window = window_text(report.window)
    if report.is_complete:
        sources = ", ".join(entry.source.value for entry in report.entries)
        return (
            f"No {what}; source(s) {sources} had complete coverage for {where} in window "
            f"{window}, so this absence is meaningful."
        )
    details = "; ".join(source_status(entry) for entry in report.missing)
    return (
        f"No {what}, BUT coverage is incomplete for {where} in window {window}: {details}. "
        "Absence here is NOT evidence that nothing happened."
    )
