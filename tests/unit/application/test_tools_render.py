"""Rendering helpers of the tools, and the `any_of` invariant they rely on."""

from __future__ import annotations

from datetime import timedelta

import pytest

from tests.builders import WINDOW, event
from triagebench.application.tools.base import ToolArguments, echo_of
from triagebench.application.tools.render import (
    clip,
    clip_result,
    duration_text,
    event_line,
    fit_lines,
    shorten,
)
from triagebench.domain.errors import InvariantViolationError
from triagebench.domain.investigation import ToolResult
from triagebench.domain.query import FieldFilter, QueryStatus, TelemetryQuerySpec
from triagebench.domain.telemetry import EventDataset

pytestmark = pytest.mark.unit


def test_shorten_collapses_whitespace_and_cuts() -> None:
    assert shorten("a  b\n c", 10) == "a b c"
    assert shorten("abcdefghij", 6) == "abc..."


def test_event_line_limits_fields() -> None:
    names = (
        "event.action",
        "event.outcome",
        "user.name",
        "user.target.name",
        "source.ip",
        "destination.ip",
    )
    fields: dict[str, str | int] = dict.fromkeys(names, "v")
    fields["process.name"] = "sshd"
    line = event_line(event(fields=fields))  # type: ignore[arg-type]
    assert line.count("=") == 6
    assert "process.name" not in line
    assert event_line(event(fields={})).startswith("2030-03-01T01:00:00Z system.auth web-1 | ")


def test_fit_lines_keeps_header_and_reports_omissions() -> None:
    text, shown = fit_lines("head", ["x" * 50] * 10, 200)
    assert shown < 10
    assert text.startswith("head\n")
    assert f"... {10 - shown} more rows not shown" in text
    assert len(text) <= 200
    whole, count = fit_lines("head", ["a", "b"], 200)
    assert (whole, count) == ("head\na\nb", 2)


def test_duration_text() -> None:
    assert duration_text(timedelta(minutes=3)) == "3 min"
    assert duration_text(timedelta(hours=21)) == "21.0 h"


def test_clip_marks_the_cut() -> None:
    assert clip("abc", 5) == "abc"
    cut = clip("x" * 100, 40)
    assert len(cut) == 40
    assert cut.endswith("[cut to budget]")
    result = ToolResult("t", QueryStatus.ERROR, "y" * 100)
    assert len(clip_result(result, 50).text) == 50
    assert clip_result(result, 500) is result


def test_echo_is_json_compatible_with_iso_times() -> None:
    echo = echo_of(ToolArguments(), WINDOW, extra=[1])
    assert echo == {"extra": [1], "start": "2030-03-01T00:00:00Z", "end": "2030-03-03T00:00:00Z"}


def test_any_of_rejects_repeated_filters() -> None:
    again = FieldFilter("source.ip", "10.0.0.1")
    with pytest.raises(InvariantViolationError):
        TelemetryQuerySpec("lab", WINDOW, (EventDataset.AUTH,), any_of=(again, again))
    spec = TelemetryQuerySpec("lab", WINDOW, (EventDataset.AUTH,), any_of=[again])  # type: ignore[arg-type]
    assert spec.any_of == (again,)
