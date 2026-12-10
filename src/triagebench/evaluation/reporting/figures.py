"""Report figures as chart data: one class per figure, each registered by name (ADR 0026).

The classes decide what is drawn; `adapters/reporting/matplotlib_figures.py` draws it.
"""

from __future__ import annotations

from collections import defaultdict

from triagebench.domain.chart import ChartData, ChartKind, Point, Series
from triagebench.evaluation.bootstrap import Interval
from triagebench.evaluation.reporting.context import ReportContext
from triagebench.evaluation.service import ConfigEvaluation

# Decisions answered from the response cache take a few seconds; the latency figure shows
# live model calls only (the same 5 s threshold as the estimate, ADR 0021).
LIVE_SECONDS = 5.0
# A comparison needs at least two models or two configurations.
_AT_LEAST = 2


def _ends(interval: Interval | None) -> tuple[float | None, float | None]:
    return (None, None) if interval is None else (interval.low, interval.high)


def _fnr_point(config: ConfigEvaluation, label: str) -> Point | None:
    fnr = config.summary.confusion.fnr
    if fnr is None:
        return None
    low, high = _ends(config.intervals.get("fnr"))
    return Point(label=label, x=fnr, x_low=low, x_high=high)


def _tradeoff_point(config: ConfigEvaluation) -> Point | None:
    fnr = config.summary.confusion.fnr
    escalation = config.summary.confusion.escalation_rate
    if fnr is None or escalation is None:
        return None
    x_low, x_high = _ends(config.intervals.get("escalation_rate"))
    y_low, y_high = _ends(config.intervals.get("fnr"))
    return Point(config.label, escalation, fnr, x_low, x_high, y_low, y_high)


def _series_by_model(context: ReportContext, points: dict[str, list[Point]]) -> tuple[Series, ...]:
    return tuple(Series(model, tuple(points[model])) for model in context.models if points[model])


class TradeoffFigure:
    """Escalation rate (analyst workload) against FNR (missed attacks), 95 % CIs on both."""

    name = "tradeoff"

    def build(self, context: ReportContext) -> ChartData | None:
        """One series per model, one point per configuration."""
        points: dict[str, list[Point]] = defaultdict(list)
        for config in context.report.configs:
            point = _tradeoff_point(config)
            if point is not None:
                points[config.model].append(point)
        series = _series_by_model(context, points)
        if not series:
            return None
        return ChartData(
            name=self.name,
            kind=ChartKind.SCATTER,
            title=f"{context.experiment_name}: workload against missed attacks",
            x_label="Escalation rate (share of alerts sent to an analyst)",
            y_label="False-dismissal rate (FNR)",
            series=series,
            note="Lower left is better. Bars: 95 % bootstrap CIs.",
        )


class ModelComparisonFigure:
    """FNR per configuration, one row per configuration, grouped by model."""

    name = "models"

    def build(self, context: ReportContext) -> ChartData | None:
        """Only for experiments with two or more models."""
        if len(context.models) < _AT_LEAST:
            return None
        points: dict[str, list[Point]] = defaultdict(list)
        for config in context.report.configs:
            point = _fnr_point(config, f"{config.label} ({config.model})")
            if point is not None:
                points[config.model].append(point)
        series = _series_by_model(context, points)
        if not series:
            return None
        return ChartData(
            name=self.name,
            kind=ChartKind.FOREST,
            title=f"{context.experiment_name}: false-dismissal rate by model",
            x_label="False-dismissal rate (FNR) with 95 % CI",
            y_label="Configuration",
            series=series,
        )


class AblationForestFigure:
    """FNR of every configuration of one model, with the reference configuration as a line."""

    name = "ablation_forest"

    def build(self, context: ReportContext) -> ChartData | None:
        """Only for a single-model experiment with two or more configurations."""
        configs = context.report.configs
        if len(context.models) != 1 or len(configs) < _AT_LEAST:
            return None
        points = tuple(p for c in configs if (p := _fnr_point(c, c.label)) is not None)
        if not points:
            return None
        reference = context.config(context.reference) if context.reference else None
        reference_x = None if reference is None else reference.summary.confusion.fnr
        return ChartData(
            name=self.name,
            kind=ChartKind.FOREST,
            title=f"{context.experiment_name}: false-dismissal rate per configuration",
            x_label="False-dismissal rate (FNR) with 95 % CI",
            y_label="Configuration",
            series=(Series(context.models[0], points),),
            reference_x=reference_x,
            note="" if reference is None else f"Line: {reference.label}.",
        )


class LatencyFigure:
    """Seconds per live decision, one distribution per configuration and model."""

    name = "latency"

    def build(self, context: ReportContext) -> ChartData | None:
        """Box plots of live (uncached) decision times."""
        values: dict[str, list[float]] = defaultdict(list)
        for record in context.records:
            if record.seconds >= LIVE_SECONDS:
                values[f"{record.config_label} ({record.model})"].append(record.seconds)
        if not values:
            return None
        series = tuple(Series(name, values=tuple(sorted(v))) for name, v in sorted(values.items()))
        return ChartData(
            name=self.name,
            kind=ChartKind.DISTRIBUTION,
            title=f"{context.experiment_name}: seconds per decision",
            x_label="Seconds per decision (live model calls)",
            y_label="Configuration",
            series=series,
            note=f"Decisions under {LIVE_SECONDS:.0f} s (cached replays) are left out.",
        )
