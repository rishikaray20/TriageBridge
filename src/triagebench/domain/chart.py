"""Chart data for report figures: what to draw, not how (ADR 0026).

The evaluation layer turns metrics into these values; a `FigureWriter` adapter draws them.
Keeping the data plain makes every figure testable without a plotting library and lets a
second renderer (the dashboard) draw the same numbers.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from triagebench.domain.errors import InvariantViolationError


class ChartKind(StrEnum):
    """The figure forms the reports use."""

    # x and y both rates with 95 % CIs on both axes (trade-off scatter).
    SCATTER = "scatter"
    # One horizontal row per point with a CI bar on x (forest plot, per-model comparison).
    FOREST = "forest"
    # One distribution per series (box plot with the raw values over it).
    DISTRIBUTION = "distribution"


def _check_interval(label: str, value: float, low: float | None, high: float | None) -> None:
    if (low is None) != (high is None):
        raise InvariantViolationError(f"{label}: a CI needs both ends")
    if low is not None and high is not None and not low <= value <= high:
        raise InvariantViolationError(f"{label}: CI [{low}, {high}] excludes {value}")


@dataclass(frozen=True, slots=True)
class Point:
    """One labelled value, optionally with a CI on x and on y."""

    label: str
    x: float
    y: float = 0.0
    x_low: float | None = None
    x_high: float | None = None
    y_low: float | None = None
    y_high: float | None = None

    def __post_init__(self) -> None:
        """A CI, when given, has both ends and contains its value."""
        _check_interval(self.label, self.x, self.x_low, self.x_high)
        _check_interval(self.label, self.y, self.y_low, self.y_high)


@dataclass(frozen=True, slots=True)
class Series:
    """A named group of points (one colour and marker in a figure)."""

    name: str
    points: tuple[Point, ...] = ()
    # DISTRIBUTION only: the raw values summarised by the series.
    values: tuple[float, ...] = ()


@dataclass(frozen=True, slots=True)
class ChartData:
    """A complete figure: kind, labels, series and an optional reference line on x."""

    name: str
    kind: ChartKind
    title: str
    x_label: str
    y_label: str
    series: tuple[Series, ...]
    reference_x: float | None = None
    note: str = ""

    def __post_init__(self) -> None:
        """A safe file name and at least one series."""
        if not self.name or not self.name.replace("_", "").isalnum() or not self.name.isascii():
            raise InvariantViolationError(f"figure name {self.name!r} must be [A-Za-z0-9_]")
        if not self.series:
            raise InvariantViolationError(f"figure {self.name} has no series")
