"""Chart data invariants (ADR 0026)."""

from __future__ import annotations

import pytest

from triagebench.domain.chart import ChartData, ChartKind, Point, Series
from triagebench.domain.errors import InvariantViolationError

pytestmark = pytest.mark.unit


def test_point_with_intervals() -> None:
    point = Point("a", 0.5, 0.2, 0.4, 0.6, 0.1, 0.3)
    assert (point.x_low, point.y_high) == (0.4, 0.3)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"x_low": 0.1},
        {"x_low": 0.6, "x_high": 0.9},
        {"y_low": 0.0, "y_high": 0.1, "y": 0.5},
    ],
)
def test_point_interval_must_be_complete_and_contain_the_value(kwargs: dict[str, float]) -> None:
    with pytest.raises(InvariantViolationError):
        Point("a", 0.5, **kwargs)


@pytest.mark.parametrize("name", ["", "a b", "../x", "fig/1", "é"])
def test_chart_name_must_be_a_safe_file_name(name: str) -> None:
    with pytest.raises(InvariantViolationError, match="name"):
        ChartData(name, ChartKind.SCATTER, "t", "x", "y", (Series("s"),))


def test_chart_needs_a_series() -> None:
    with pytest.raises(InvariantViolationError, match="no series"):
        ChartData("ok_1", ChartKind.FOREST, "t", "x", "y", ())
