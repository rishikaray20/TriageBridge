"""What an investigation tool sees and returns.

`TimeHorizon` bounds every query relative to the alert time (ADR 0012): an analyst triaging
live cannot look far into the future. `ToolResult` carries the coverage-aware status of
`QueryResult` plus a compact text rendering for the model.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from triagebench.domain.alert import Alert
from triagebench.domain.errors import InvariantViolationError
from triagebench.domain.frozen import freeze_mapping
from triagebench.domain.query import QueryStatus
from triagebench.domain.telemetry import EventDataset
from triagebench.domain.time import TimeWindow, ensure_utc


@dataclass(frozen=True, slots=True)
class TimeHorizon:
    """How far before and after the alert time tools may look."""

    look_back: timedelta = timedelta(hours=24)
    look_ahead: timedelta = timedelta(hours=1)

    def __post_init__(self) -> None:
        """Look-back must be positive; look-ahead may be zero but not negative."""
        if self.look_back <= timedelta(0) or self.look_ahead < timedelta(0):
            raise InvariantViolationError("look_back must be > 0 and look_ahead >= 0")

    def window_for(self, moment: datetime) -> TimeWindow:
        """The widest window tools may query for an alert at `moment`."""
        ahead = self.look_ahead if self.look_ahead > timedelta(0) else timedelta(seconds=1)
        return TimeWindow.around(moment, self.look_back, ahead)


@dataclass(frozen=True, slots=True)
class InvestigationContext:
    """The alert under investigation and the time bounds every tool must respect."""

    alert: Alert
    horizon: TimeHorizon = field(default_factory=TimeHorizon)

    @property
    def scenario_id(self) -> str:
        """Scenario of the alert (selects the SIEM indices)."""
        return self.alert.scenario_id

    @property
    def window(self) -> TimeWindow:
        """The full allowed window around the alert."""
        return self.horizon.window_for(self.alert.timestamp)

    def clamp(self, start: datetime | None, end: datetime | None) -> TimeWindow:
        """Intersect a requested window with the allowed one.

        Missing bounds default to the allowed bounds. A request that lies entirely outside
        the allowed window falls back to the allowed window, so tools never see the future
        beyond the horizon.
        """
        allowed = self.window
        lower = ensure_utc(start, field="start") if start is not None else allowed.start
        upper = ensure_utc(end, field="end") if end is not None else allowed.end
        if lower >= upper:
            return allowed
        return TimeWindow(lower, upper).intersection(allowed) or allowed


@dataclass(frozen=True, slots=True)
class ToolResult:
    """Outcome of one tool call.

    `coverage_verified` lists the sources whose coverage was complete for `host` within
    `window`; only `check_coverage` (and tools that run a coverage check) fill it.
    """

    tool: str
    status: QueryStatus
    text: str
    row_count: int = 0
    truncated: bool = False
    # The arguments as the tool interpreted them (after clamping), JSON-compatible.
    query_echo: Mapping[str, object] = field(default_factory=dict)
    window: TimeWindow | None = None
    host: str | None = None
    sources: tuple[EventDataset, ...] = ()
    coverage_verified: tuple[EventDataset, ...] = ()
    detail: str = ""
    # Argument repairs applied before the tool ran (e.g. a JSON string parsed into a list),
    # so lenient argument handling stays visible in the ledger.
    coercions: tuple[str, ...] = ()
    # True when the result was computed offline from the arguments alone (the class of an
    # IP address), not retrieved from telemetry or documentation. It is a fact about the
    # argument, never an explanation, so the gate does not accept it as benign evidence.
    derived: bool = False

    def __post_init__(self) -> None:
        """Keep status, counts and truncation consistent."""
        if not self.tool.strip():
            raise InvariantViolationError("ToolResult.tool must be non-empty")
        if self.row_count < 0:
            raise InvariantViolationError("ToolResult.row_count must be >= 0")
        if self.status is QueryStatus.HIT and self.row_count == 0:
            raise InvariantViolationError("a HIT tool result must report rows")
        if self.status is not QueryStatus.HIT and self.row_count:
            msg = f"a {self.status} tool result cannot report rows"
            raise InvariantViolationError(msg)
        if self.truncated and self.status is not QueryStatus.HIT:
            raise InvariantViolationError("only a HIT can be truncated")
        if not set(self.coverage_verified) <= set(self.sources):
            raise InvariantViolationError("coverage_verified must be a subset of sources")
        if self.derived and self.status is not QueryStatus.HIT:
            raise InvariantViolationError("only a HIT can be derived")
        object.__setattr__(self, "query_echo", freeze_mapping(self.query_echo))

    @property
    def summary(self) -> str:
        """One line for the ledger: status, rows and truncation."""
        more = " (truncated)" if self.truncated else ""
        return f"{self.tool}: {self.status} rows={self.row_count}{more}"
