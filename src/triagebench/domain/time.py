"""UTC time helpers and the `TimeWindow` value object (ADR 0010)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from triagebench.domain.errors import InvariantViolationError


def ensure_utc(value: datetime, *, field: str = "timestamp") -> datetime:
    """Return `value` converted to UTC, rejecting naive datetimes.

    Args:
        value: A timezone-aware datetime.
        field: Name used in the error message.

    Raises:
        InvariantViolationError: If `value` has no timezone.
    """
    if value.tzinfo is None or value.utcoffset() is None:
        msg = f"{field} must be timezone-aware, got naive {value.isoformat()}"
        raise InvariantViolationError(msg)
    return value.astimezone(UTC)


def from_epoch(seconds: float) -> datetime:
    """Convert POSIX epoch seconds to an aware UTC datetime."""
    return datetime.fromtimestamp(seconds, tz=UTC)


@dataclass(frozen=True, slots=True)
class TimeWindow:
    """A half-open UTC interval `[start, end)` with `start < end`."""

    start: datetime
    end: datetime

    def __post_init__(self) -> None:
        """Normalise both bounds to UTC and check ordering."""
        start = ensure_utc(self.start, field="TimeWindow.start")
        end = ensure_utc(self.end, field="TimeWindow.end")
        if start >= end:
            msg = f"TimeWindow start {start.isoformat()} must be before end {end.isoformat()}"
            raise InvariantViolationError(msg)
        object.__setattr__(self, "start", start)
        object.__setattr__(self, "end", end)

    @classmethod
    def around(cls, center: datetime, before: timedelta, after: timedelta) -> TimeWindow:
        """Build the window `[center - before, center + after)`."""
        center_utc = ensure_utc(center, field="center")
        return cls(center_utc - before, center_utc + after)

    @property
    def duration(self) -> timedelta:
        """Length of the window."""
        return self.end - self.start

    def contains(self, moment: datetime) -> bool:
        """Return True if `moment` lies in `[start, end)`."""
        return self.start <= ensure_utc(moment) < self.end

    def overlaps(self, other: TimeWindow) -> bool:
        """Return True if the two windows share at least one instant."""
        return self.start < other.end and other.start < self.end

    def intersection(self, other: TimeWindow) -> TimeWindow | None:
        """Return the overlapping part of two windows, or None if they are disjoint."""
        if not self.overlaps(other):
            return None
        return TimeWindow(max(self.start, other.start), min(self.end, other.end))

    def split(self, step: timedelta) -> tuple[TimeWindow, ...]:
        """Cut the window into consecutive buckets of length `step` (last may be shorter).

        Raises:
            InvariantViolationError: If `step` is not positive.
        """
        if step <= timedelta(0):
            msg = f"split step must be positive, got {step}"
            raise InvariantViolationError(msg)
        buckets: list[TimeWindow] = []
        cursor = self.start
        while cursor < self.end:
            upper = min(cursor + step, self.end)
            buckets.append(TimeWindow(cursor, upper))
            cursor = upper
        return tuple(buckets)

    def __str__(self) -> str:
        """Render as `start/end` in ISO 8601."""
        return f"{self.start.isoformat()}/{self.end.isoformat()}"
