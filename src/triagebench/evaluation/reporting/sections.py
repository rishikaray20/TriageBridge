"""Report tables: one class per table, each registered by name (ADR 0026)."""

from __future__ import annotations

from triagebench.evaluation.reporting.context import ReportContext, rate, rate_ci, seconds
from triagebench.evaluation.reporting.tables import Table
from triagebench.evaluation.service import ConfigEvaluation


def _excluding(config: ConfigEvaluation) -> str:
    decided = config.excluding_system_forced
    if decided is None or not config.summary.system_forced:
        return "same"
    return rate_ci(decided.confusion.fnr, (config.excluding_intervals or {}).get("fnr"))


class SummaryTable:
    """FNR and escalation rate with 95 % CIs, F1 and system-forced decisions per config."""

    name = "summary"

    def build(self, context: ReportContext) -> Table | None:
        """One row per configuration and model."""
        if not context.report.configs:
            return None
        rows = tuple(
            (
                c.label,
                c.model,
                str(c.summary.confusion.n),
                rate_ci(c.summary.confusion.fnr, c.intervals.get("fnr")),
                rate_ci(c.summary.confusion.escalation_rate, c.intervals.get("escalation_rate")),
                rate(c.summary.confusion.f1),
                str(c.summary.system_forced),
                _excluding(c),
            )
            for c in context.report.configs
        )
        return Table(
            name=self.name,
            caption=(
                f"{context.experiment_name}: false-dismissal rate (FNR) and escalation rate "
                "with 95 % bootstrap CIs. System-forced decisions (budget, server, parse, "
                "internal) count as escalations; the last column leaves them out."
            ),
            columns=(
                "Configuration",
                "Model",
                "n",
                "FNR [95% CI]",
                "Escalation [95% CI]",
                "F1",
                "System-forced",
                "FNR excl. forced",
            ),
            rows=rows,
            numeric=(False, False, True, True, True, True, True, True),
        )


class ComparisonTable:
    """Paired comparisons with raw and Holm-adjusted p-values."""

    name = "comparisons"

    def build(self, context: ReportContext) -> Table | None:
        """One row per comparison; None without comparisons."""
        if not context.report.comparisons:
            return None
        names = {c.config_id: f"{c.label} ({c.model})" for c in context.report.configs}
        rows = tuple(
            (
                names.get(row.request.config_a, row.request.config_a),
                names.get(row.request.config_b, row.request.config_b),
                str(row.request.mode),
                str(row.counts.only_a),
                str(row.counts.only_b),
                f"{row.counts.p_value:.4f}",
                f"{row.p_holm:.4f}",
            )
            for row in context.report.comparisons
        )
        return Table(
            name=self.name,
            caption=(
                f"{context.experiment_name}: exact McNemar tests on paired alerts; "
                "'only A' counts alerts where only A succeeded."
            ),
            columns=("A", "B", "Mode", "Only A", "Only B", "p", "Holm p"),
            rows=rows,
            numeric=(False, False, False, True, True, True, True),
        )


class LatencyTable:
    """Wall-clock seconds and tokens per decision."""

    name = "latency"

    def build(self, context: ReportContext) -> Table | None:
        """Median, p95 and mean seconds and mean tokens per configuration."""
        if not context.report.configs:
            return None
        rows = tuple(
            (
                c.label,
                c.model,
                seconds(c.summary.seconds.p50),
                seconds(c.summary.seconds.p95),
                seconds(c.summary.seconds.mean),
                seconds(c.summary.tokens.mean),
            )
            for c in context.report.configs
        )
        return Table(
            name=self.name,
            caption=(
                f"{context.experiment_name}: seconds per decision (median, p95, mean; "
                "cached replays included) and mean tokens."
            ),
            columns=("Configuration", "Model", "Median s", "p95 s", "Mean s", "Mean tokens"),
            rows=rows,
            numeric=(False, False, True, True, True, True),
        )
