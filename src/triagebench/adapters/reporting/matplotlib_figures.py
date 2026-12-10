"""`FigureWriter` with matplotlib (Agg): PDF for the paper, PNG for Markdown (ADR 0026).

Colour-blind-safe by construction: the categorical palette below passed the dataviz
validator (CVD separation worst adjacent pair Delta E 11.8, normal-vision floor 20.5;
docs/notes/report_figures.md), hues are used in fixed slot order, and every series also has
its own marker shape and a direct label, so identity never rests on colour alone. Four
slots sit under 3:1 contrast on white, which the labels and the matching tables relieve.
Files carry no timestamps, so equal data gives equal files.
"""

from __future__ import annotations

from pathlib import Path

# `Figure` is used directly, never pyplot, so no GUI backend or global state is involved;
# `savefig` picks the PDF or Agg canvas from the file suffix.
from matplotlib.axes import Axes
from matplotlib.figure import Figure

from triagebench.domain.chart import ChartData, ChartKind, Point, Series
from triagebench.domain.errors import ExternalServiceError

PALETTE = ("#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647")
MARKERS = ("o", "s", "^", "D", "v", "P", "X", "*")
TEXT = "#333333"
MUTED = "#8a8a8a"
GRID = "#e6e6e6"
_PDF_METADATA = {"CreationDate": None, "Creator": None, "Producer": None}
_PNG_METADATA = {"Software": None}
_RIGHT_EDGE = 0.8


def _style(axes: Axes, chart: ChartData) -> None:
    axes.set_title(chart.title, fontsize=10, color=TEXT, loc="left")
    axes.set_xlabel(chart.x_label, fontsize=9, color=TEXT)
    axes.set_ylabel(chart.y_label, fontsize=9, color=TEXT)
    axes.grid(visible=True, color=GRID, linewidth=0.6)
    axes.set_axisbelow(True)
    axes.tick_params(colors=TEXT, labelsize=8)
    for side in ("top", "right"):
        axes.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        axes.spines[side].set_color(MUTED)


def _errors(value: float, low: float | None, high: float | None) -> list[list[float]] | None:
    if low is None or high is None:
        return None
    return [[value - low], [high - value]]


def _point(axes: Axes, point: Point, slot: int, row: float | None, label: str | None) -> None:
    """Draw `point` at its own y (scatter) or at `row` (forest, no y interval)."""
    axes.errorbar(
        [point.x],
        [point.y if row is None else row],
        xerr=_errors(point.x, point.x_low, point.x_high),
        yerr=_errors(point.y, point.y_low, point.y_high) if row is None else None,
        fmt=MARKERS[slot % len(MARKERS)],
        color=PALETTE[slot % len(PALETTE)],
        markersize=6,
        markeredgecolor="white",
        markeredgewidth=1.0,
        elinewidth=1.2,
        capsize=2,
        label=label,
    )


def _scatter(axes: Axes, chart: ChartData) -> None:
    for slot, series in enumerate(chart.series):
        for index, point in enumerate(series.points):
            _point(axes, point, slot, None, series.name if index == 0 else None)
            # Labels near the right edge go to the left of their point.
            left = point.x > _RIGHT_EDGE
            axes.annotate(
                point.label,
                (point.x, point.y),
                xytext=(-5 if left else 5, 4),
                textcoords="offset points",
                ha="right" if left else "left",
                fontsize=7,
                color=TEXT,
            )
    axes.set_xlim(-0.02, 1.02)
    axes.set_ylim(-0.02, 1.02)


def _forest(axes: Axes, chart: ChartData) -> None:
    rows: list[tuple[int, Series, Point]] = [
        (slot, series, point) for slot, series in enumerate(chart.series) for point in series.points
    ]
    for row, (slot, series, point) in enumerate(rows):
        first = point is series.points[0]
        _point(axes, point, slot, float(-row), series.name if first else None)
    axes.set_yticks([float(-row) for row in range(len(rows))])
    axes.set_yticklabels([point.label for _, _, point in rows])
    if chart.reference_x is not None:
        axes.axvline(chart.reference_x, color=MUTED, linestyle="--", linewidth=1.0)
    axes.set_xlim(-0.02, 1.02)


def _distribution(axes: Axes, chart: ChartData) -> None:
    data = [list(series.values) for series in chart.series]
    positions = [float(-row) for row in range(len(chart.series))]
    boxes = axes.boxplot(
        data,
        positions=positions,
        orientation="horizontal",
        widths=0.5,
        showfliers=False,
        patch_artist=True,
    )
    for slot, patch in enumerate(boxes["boxes"]):
        patch.set_facecolor("white")
        patch.set_edgecolor(PALETTE[slot % len(PALETTE)])
        patch.set_linewidth(1.5)
    for line in boxes["medians"]:
        line.set_color(TEXT)
    for position, values in zip(positions, data, strict=True):
        # Deterministic spread instead of random jitter.
        offsets = [0.18 * ((i % 5) - 2) / 2 for i in range(len(values))]
        axes.scatter(values, [position + o for o in offsets], s=8, color=MUTED, zorder=3)
    axes.set_yticks(positions)
    axes.set_yticklabels([series.name for series in chart.series])


_DRAW = {
    ChartKind.SCATTER: _scatter,
    ChartKind.FOREST: _forest,
    ChartKind.DISTRIBUTION: _distribution,
}


class MatplotlibFigureWriter:
    """Draws `ChartData` to `<directory>/<name>.pdf` and `.png`."""

    def __init__(self, dpi: int = 200) -> None:
        """PNG resolution in dots per inch."""
        self._dpi = dpi

    def write(self, chart: ChartData, directory: str) -> tuple[str, ...]:
        """Draw and save `chart`; return the two paths.

        Raises:
            ExternalServiceError: If a file cannot be written.
        """
        figure = self._draw(chart)
        folder = Path(directory)
        pdf, png = folder / f"{chart.name}.pdf", folder / f"{chart.name}.png"
        try:
            folder.mkdir(parents=True, exist_ok=True)
            figure.savefig(pdf, metadata=_PDF_METADATA)
            figure.savefig(png, dpi=self._dpi, metadata=_PNG_METADATA)
        except OSError as error:
            raise ExternalServiceError(f"cannot write figure {chart.name}: {error}") from error
        return (str(pdf), str(png))

    def _draw(self, chart: ChartData) -> Figure:
        rows = sum(max(len(s.points), 1) for s in chart.series)
        height = 3.6 if chart.kind is ChartKind.SCATTER else 1.2 + 0.32 * rows
        figure = Figure(figsize=(6.4, height), layout="constrained")
        axes = figure.add_subplot()
        _DRAW[chart.kind](axes, chart)
        _style(axes, chart)
        if len(chart.series) > 1 and chart.kind is not ChartKind.DISTRIBUTION:
            # Outside the axes, so it never covers a point or an interval.
            axes.legend(fontsize=8, frameon=False, loc="upper left", bbox_to_anchor=(1.0, 1.0))
        if chart.note:
            # supxlabel, unlike free text, gets its own space from the constrained layout.
            figure.supxlabel(chart.note, x=0.01, ha="left", fontsize=7, color=MUTED)
        return figure
