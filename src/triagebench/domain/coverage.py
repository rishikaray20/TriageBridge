"""Data coverage: does telemetry exist for a source, host and time window?

Coverage is what turns an empty search into evidence. An empty result means "nothing
happened" only if the source was collecting data for that host during that window.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta

from triagebench.domain.errors import InvariantViolationError
from triagebench.domain.telemetry import EventDataset
from triagebench.domain.time import TimeWindow


@dataclass(frozen=True, slots=True)
class SourceCoverage:
    """Coverage of one log source (optionally on one host) within a window.

    A gap is a bucket of the configured granularity that holds no events.
    """

    source: EventDataset
    window: TimeWindow
    event_count: int
    gaps: tuple[TimeWindow, ...] = ()
    host: str | None = None

    def __post_init__(self) -> None:
        """Validate counts and that every gap lies inside the window."""
        if self.event_count < 0:
            msg = f"event_count must be >= 0, got {self.event_count}"
            raise InvariantViolationError(msg)
        for gap in self.gaps:
            if gap.start < self.window.start or gap.end > self.window.end:
                msg = f"gap {gap} lies outside coverage window {self.window}"
                raise InvariantViolationError(msg)
        if self.event_count == 0 and not self.gaps:
            object.__setattr__(self, "gaps", (self.window,))

    @property
    def has_data(self) -> bool:
        """True if at least one event exists in the window."""
        return self.event_count > 0

    @property
    def is_complete(self) -> bool:
        """True if there is data and no gap anywhere in the window."""
        return self.has_data and not self.gaps

    @property
    def gap_duration(self) -> timedelta:
        """Total time without events."""
        return sum((gap.duration for gap in self.gaps), timedelta(0))


@dataclass(frozen=True, slots=True)
class CoverageReport:
    """Coverage for every requested source within one window."""

    window: TimeWindow
    entries: tuple[SourceCoverage, ...]
    bucket: timedelta

    def __post_init__(self) -> None:
        """Require at least one entry, matching windows and a positive bucket size."""
        if not self.entries:
            raise InvariantViolationError("CoverageReport needs at least one source entry")
        if self.bucket <= timedelta(0):
            msg = f"bucket must be positive, got {self.bucket}"
            raise InvariantViolationError(msg)
        for entry in self.entries:
            if entry.window != self.window:
                msg = f"entry window {entry.window} differs from report window {self.window}"
                raise InvariantViolationError(msg)

    @property
    def is_complete(self) -> bool:
        """True if every source has data and no gaps in the window."""
        return all(entry.is_complete for entry in self.entries)

    @property
    def total_events(self) -> int:
        """Sum of events over all entries."""
        return sum(entry.event_count for entry in self.entries)

    @property
    def missing(self) -> tuple[SourceCoverage, ...]:
        """Entries that lack data or have gaps."""
        return tuple(entry for entry in self.entries if not entry.is_complete)
