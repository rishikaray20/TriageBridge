"""MatplotlibFigureWriter draws every chart kind to PDF and PNG, byte-stable (ADR 0026)."""

from __future__ import annotations

from pathlib import Path

import pytest

from triagebench.adapters.reporting.matplotlib_figures import (
    MARKERS,
    PALETTE,
    MatplotlibFigureWriter,
)
from triagebench.domain.chart import ChartData, ChartKind, Point, Series
from triagebench.domain.errors import ExternalServiceError

pytestmark = pytest.mark.unit

SCATTER = ChartData(
    "tradeoff",
    ChartKind.SCATTER,
    "t",
    "escalation",
    "fnr",
    (
        Series("m-small", (Point("react", 0.3, 0.5, 0.2, 0.4, 0.3, 0.7), Point("es", 0.95, 0.0))),
        Series("m-big", (Point("react", 0.5, 0.2),)),
    ),
    note="Lower left is better.",
)
FOREST = ChartData(
    "forest",
    ChartKind.FOREST,
    "t",
    "fnr",
    "config",
    (Series("m", (Point("a", 0.2, x_low=0.1, x_high=0.4), Point("b", 0.6))),),
    reference_x=0.2,
)
DISTRIBUTION = ChartData(
    "latency",
    ChartKind.DISTRIBUTION,
    "t",
    "seconds",
    "config",
    (Series("a", values=(10.0, 20.0, 35.0)), Series("b", values=(50.0,))),
)


@pytest.mark.parametrize("chart", [SCATTER, FOREST, DISTRIBUTION], ids=lambda c: c.name)
def test_writes_pdf_and_png(tmp_path: Path, chart: ChartData) -> None:
    pdf, png = MatplotlibFigureWriter(dpi=60).write(chart, str(tmp_path / "figures"))
    assert Path(pdf).read_bytes().startswith(b"%PDF")
    assert Path(png).read_bytes().startswith(b"\x89PNG")
    assert Path(pdf).name == f"{chart.name}.pdf"


def test_equal_data_gives_equal_files(tmp_path: Path) -> None:
    writer = MatplotlibFigureWriter(dpi=60)
    first = [Path(p).read_bytes() for p in writer.write(SCATTER, str(tmp_path / "a"))]
    second = [Path(p).read_bytes() for p in writer.write(SCATTER, str(tmp_path / "b"))]
    assert first == second


def test_palette_and_markers_cover_eight_series() -> None:
    assert len(PALETTE) == len(set(PALETTE)) == 8
    assert len(MARKERS) == len(set(MARKERS)) == 8


def test_unwritable_directory_is_an_external_error(tmp_path: Path) -> None:
    blocker = tmp_path / "file"
    blocker.write_text("x")
    with pytest.raises(ExternalServiceError, match="tradeoff"):
        MatplotlibFigureWriter(dpi=60).write(SCATTER, str(blocker / "sub"))
