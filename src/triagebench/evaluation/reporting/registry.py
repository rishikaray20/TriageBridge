"""The report registry: tables and figures by name; new ones register, none are edited.

`default_registry()` lists what `tb report build` produces. A new table or figure is a new
class with `name` and `build(context)` registered here (open for extension, ADR 0026).
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Protocol

from triagebench.domain.chart import ChartData
from triagebench.domain.errors import ConfigurationError
from triagebench.evaluation.reporting.context import ReportContext
from triagebench.evaluation.reporting.figures import (
    AblationForestFigure,
    LatencyFigure,
    ModelComparisonFigure,
    TradeoffFigure,
)
from triagebench.evaluation.reporting.sections import ComparisonTable, LatencyTable, SummaryTable
from triagebench.evaluation.reporting.tables import Table


class TableSection(Protocol):
    """Builds one table, or None when the experiment has nothing for it."""

    @property
    def name(self) -> str:
        """Unique name; also the LaTeX label suffix."""
        ...

    def build(self, context: ReportContext) -> Table | None:
        """The table for `context`."""
        ...


class FigureSection(Protocol):
    """Builds one figure's data, or None when the experiment has nothing for it."""

    @property
    def name(self) -> str:
        """Unique name; also the file name."""
        ...

    def build(self, context: ReportContext) -> ChartData | None:
        """The chart data for `context`."""
        ...


class ReportRegistry:
    """Ordered tables and figures with unique names."""

    def __init__(
        self, tables: Iterable[TableSection] = (), figures: Iterable[FigureSection] = ()
    ) -> None:
        """Register `tables` and `figures` in order."""
        self._tables: dict[str, TableSection] = {}
        self._figures: dict[str, FigureSection] = {}
        for table in tables:
            self.register_table(table)
        for figure in figures:
            self.register_figure(figure)

    def register_table(self, table: TableSection) -> None:
        """Add a table.

        Raises:
            ConfigurationError: If the name is taken.
        """
        if table.name in self._tables:
            raise ConfigurationError(f"table {table.name!r} is already registered")
        self._tables[table.name] = table

    def register_figure(self, figure: FigureSection) -> None:
        """Add a figure.

        Raises:
            ConfigurationError: If the name is taken.
        """
        if figure.name in self._figures:
            raise ConfigurationError(f"figure {figure.name!r} is already registered")
        self._figures[figure.name] = figure

    @property
    def tables(self) -> tuple[TableSection, ...]:
        """Tables in registration order."""
        return tuple(self._tables.values())

    @property
    def figures(self) -> tuple[FigureSection, ...]:
        """Figures in registration order."""
        return tuple(self._figures.values())


def default_registry() -> ReportRegistry:
    """The paper's tables and figures."""
    return ReportRegistry(
        tables=(SummaryTable(), ComparisonTable(), LatencyTable()),
        figures=(
            TradeoffFigure(),
            ModelComparisonFigure(),
            AblationForestFigure(),
            LatencyFigure(),
        ),
    )
