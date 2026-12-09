"""Time estimate before launch: live pairs x seconds per alert (ADR 0018, ADR 0021).

Seconds per alert are the mean `seconds` of stored, non-retryable, live records of the
same strategy and model across all experiments (infrastructure failures would distort the
mean, and replayed records take only seconds, so records at or below
`CACHED_SECONDS_PER_ALERT` are not live measurements); with nothing measured, the spec's
`default_seconds_per_alert`. With a `CacheForecast`, pairs the response cache will answer
cost `CACHED_SECONDS_PER_ALERT` each.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from statistics import fmean

from triagebench.application.experiments.forecast import CACHED_SECONDS_PER_ALERT, CacheForecast
from triagebench.application.experiments.plan import PendingPair, WorkPlan, plan_work
from triagebench.application.experiments.spec import Experiment
from triagebench.domain.experiment import RunConfig
from triagebench.ports.experiments import AlertSetSource, ResultsStore

_SECONDS_PER_HOUR = 3600.0


@dataclass(frozen=True, slots=True)
class EstimateRow:
    """One config: remaining pairs and the seconds per alert used for it."""

    config: RunConfig
    remaining: int
    seconds_per_alert: float
    measured: bool
    samples: int = 0
    cached: int = 0

    @property
    def live(self) -> int:
        """Remaining pairs that need the model (not answered by the response cache)."""
        return self.remaining - self.cached

    @property
    def seconds(self) -> float:
        """Estimated seconds for this config's remaining pairs."""
        return self.live * self.seconds_per_alert + self.cached * CACHED_SECONDS_PER_ALERT


@dataclass(frozen=True, slots=True)
class Estimate:
    """Per-config rows and totals of an experiment's remaining work."""

    experiment_id: str
    rows: tuple[EstimateRow, ...]
    total_pairs: int

    @property
    def remaining_pairs(self) -> int:
        """Pairs still to run (new and retries)."""
        return sum(row.remaining for row in self.rows)

    @property
    def cached_pairs(self) -> int:
        """Remaining pairs the response cache will answer."""
        return sum(row.cached for row in self.rows)

    @property
    def total_seconds(self) -> float:
        """Estimated seconds for all remaining pairs (one worker)."""
        return sum(row.seconds for row in self.rows)

    @property
    def total_hours(self) -> float:
        """`total_seconds` in hours."""
        return self.total_seconds / _SECONDS_PER_HOUR

    def exceeds(self, hours: float) -> bool:
        """True if the estimate is longer than `hours` (8 h needs the owner's approval)."""
        return self.total_seconds > hours * _SECONDS_PER_HOUR


class ExperimentPlanner:
    """Plans, reports status and estimates an experiment from stored results."""

    def __init__(self, alert_sets: AlertSetSource, results: ResultsStore) -> None:
        """Wire the frozen alert sets and the results store."""
        self._alert_sets = alert_sets
        self._results = results

    def plan(self, experiment: Experiment) -> WorkPlan:
        """Pending pairs in run order and per-config status.

        Raises:
            NotFoundError: If the alert set has not been frozen yet.
            ConfigurationError: If `limit` exceeds the alert set.
        """
        records = self._results.records(experiment.experiment_id)
        return plan_work(experiment, self._alert_sets, records)

    def estimate(self, experiment: Experiment, forecast: CacheForecast | None = None) -> Estimate:
        """Estimate the remaining work (see the module docstring).

        Raises:
            NotFoundError: If the alert set has not been frozen yet.
            ConfigurationError: If `limit` exceeds the alert set.
        """
        plan = self.plan(experiment)
        measured = self._measured_seconds()
        cached = _cached_counts(plan.pending, forecast)
        rows = []
        for status in plan.statuses:
            samples = measured.get((status.config.strategy, status.config.model), [])
            rows.append(
                EstimateRow(
                    config=status.config,
                    remaining=status.pending,
                    seconds_per_alert=(
                        fmean(samples) if samples else experiment.default_seconds_per_alert
                    ),
                    measured=bool(samples),
                    samples=len(samples),
                    cached=cached.get(status.config.config_id, 0),
                )
            )
        return Estimate(experiment.experiment_id, tuple(rows), plan.total_pairs)

    def _measured_seconds(self) -> dict[tuple[str, str], list[float]]:
        seconds: dict[tuple[str, str], list[float]] = defaultdict(list)
        for experiment_id in self._results.experiments():
            for record in self._results.records(experiment_id):
                if not record.retryable and record.seconds > CACHED_SECONDS_PER_ALERT:
                    seconds[(record.strategy, record.model)].append(record.seconds)
        return seconds


def _cached_counts(
    pending: tuple[PendingPair, ...], forecast: CacheForecast | None
) -> dict[str, int]:
    counts: dict[str, int] = defaultdict(int)
    if forecast is None:
        return counts
    for pair in pending:
        if forecast.is_cached(pair.config.config_id, pair.alert_id):
            counts[pair.config.config_id] += 1
    return counts
