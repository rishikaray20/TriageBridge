"""Shared machinery of the investigation tools.

Time arguments, clamping, the query echo, and the guarantee that `run` never raises
(Template Method).

Every tool accepts optional `start`/`end` (ISO 8601; a time without a zone is read as UTC,
ADR 0010) and clamps them to the context's horizon (ADR 0012), so no tool sees beyond it.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Mapping
from datetime import UTC, datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from triagebench.application.tools.render import clip_result, iso
from triagebench.domain.investigation import InvestigationContext, ToolResult
from triagebench.domain.query import QueryStatus
from triagebench.domain.time import TimeWindow

_TIME_HELP = (
    "ISO 8601 time, e.g. 2022-01-21T00:00:00Z (UTC if no zone). Clamped to the allowed "
    "window around the alert (by default 24 h before to 1 h after)."
)


class ToolArguments(BaseModel):
    """Base of every tool's input model: optional time bounds, no unknown arguments."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    start: datetime | None = Field(default=None, description=f"Window start. {_TIME_HELP}")
    end: datetime | None = Field(default=None, description=f"Window end. {_TIME_HELP}")

    @field_validator("start", "end")
    @classmethod
    def _assume_utc(cls, value: datetime | None) -> datetime | None:
        if value is not None and value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value


def echo_of(arguments: ToolArguments, window: TimeWindow, **extra: object) -> dict[str, object]:
    """The arguments as interpreted: JSON-compatible, with the clamped window and `extra`."""
    echo: dict[str, object] = arguments.model_dump(mode="json", exclude_none=True)
    echo.update(extra)
    echo["start"] = iso(window.start)
    echo["end"] = iso(window.end)
    return echo


def error_result(
    tool: str,
    message: str,
    *,
    query_echo: Mapping[str, object] | None = None,
    window: TimeWindow | None = None,
) -> ToolResult:
    """An ERROR result whose text and detail explain the failure."""
    return ToolResult(
        tool=tool,
        status=QueryStatus.ERROR,
        text=f"ERROR: {message}",
        detail=message,
        query_echo=query_echo or {},
        window=window,
    )


class BaseTool[A: ToolArguments](ABC):
    """Template Method: check the argument type, clamp the window, run, never raise."""

    name: str
    description: str
    input_model: type[A]

    def __init__(self, max_chars: int) -> None:
        """Set the text budget of every rendering."""
        self._max_chars = max_chars

    def run(self, arguments: BaseModel, context: InvestigationContext) -> ToolResult:
        """Run the tool; argument mismatches and backend failures become ERROR results."""
        if not isinstance(arguments, self.input_model):
            return error_result(self.name, f"expected {self.input_model.__name__} arguments")
        window = context.clamp(arguments.start, arguments.end)
        echo = echo_of(arguments, window)
        try:
            return clip_result(self._execute(arguments, context, window), self._max_chars)
        # Failures are data (PLAN_PHASE2): any backend failure becomes an ERROR result.
        except Exception as exc:  # noqa: BLE001
            message = f"{type(exc).__name__}: {exc}"
            failed = error_result(self.name, message, query_echo=echo, window=window)
            return clip_result(failed, self._max_chars)

    @abstractmethod
    def _execute(
        self, arguments: A, context: InvestigationContext, window: TimeWindow
    ) -> ToolResult:
        """Do the tool's work inside `window` (already clamped)."""
