"""What every table and figure is built from: one experiment's evaluation and records."""

from __future__ import annotations

from dataclasses import dataclass

from triagebench.domain.experiment import DecisionRecord
from triagebench.evaluation.bootstrap import Interval
from triagebench.evaluation.service import ConfigEvaluation, EvaluationReport


@dataclass(frozen=True, slots=True)
class ReportContext:
    """One experiment: its name, evaluation and latest-attempt records (never labels).

    `reference` names a configuration label; the forest plot draws its FNR as a line.
    """

    experiment_name: str
    experiment_id: str
    report: EvaluationReport
    records: tuple[DecisionRecord, ...]
    reference: str | None = None

    def config(self, label: str) -> ConfigEvaluation | None:
        """The configuration with `label` (first model wins), if any."""
        return next((c for c in self.report.configs if c.label == label), None)

    @property
    def models(self) -> tuple[str, ...]:
        """Models in first-seen order."""
        return tuple(dict.fromkeys(c.model for c in self.report.configs))


def rate(value: float | None) -> str:
    """A rate with two decimals, or n/a."""
    return "n/a" if value is None else f"{value:.2f}"


def rate_ci(value: float | None, interval: Interval | None) -> str:
    """`0.20 [0.10, 0.35]`, or the bare rate without an interval."""
    if value is None or interval is None:
        return rate(value)
    return f"{value:.2f} [{interval.low:.2f}, {interval.high:.2f}]"


def seconds(value: float | None) -> str:
    """Seconds with no decimals, or n/a."""
    return "n/a" if value is None else f"{value:.0f}"
