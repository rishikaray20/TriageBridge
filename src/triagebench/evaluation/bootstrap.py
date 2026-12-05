"""Percentile bootstrap intervals for the rate metrics (ADR 0020), numpy only.

Every rate metric depends on an alert only through its *category*: confusion cell (TP, FN,
FP, TN) x parse failure (no, yes), eight categories in all. Resampling `n` alerts with
replacement and counting categories is therefore exactly a multinomial draw with
`n` trials and the observed category shares as probabilities, so a resample is drawn as
eight counts instead of `n` indices: 10,000 resamples cost the same for 100 or 100,000
alerts.

- **Alert-level bootstrap**: `Multinomial(n, shares)` per resample.
- **Scenario-clustered bootstrap**: draw `S` scenarios with replacement; a scenario drawn
  `k` times contributes `k` independent resamples of its own alerts, whose summed counts are
  `Multinomial(k * n_s, shares_s)`.

A resample whose metric is undefined (zero denominator) is left out of that metric's
percentiles; `Interval.valid_resamples` says how many were used. Each call creates a fresh
`numpy.random.default_rng(seed)`, so an interval depends only on the decisions and the
settings, never on what else was evaluated before it.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

from triagebench.domain.errors import InvariantViolationError
from triagebench.evaluation.metrics import RATE_NAMES, ScoredDecision, cell_index

CATEGORIES = 8
DEFAULT_RESAMPLES = 10_000
DEFAULT_CONFIDENCE = 0.95

Counts = npt.NDArray[np.int64]
Floats = npt.NDArray[np.float64]


@dataclass(frozen=True, slots=True)
class BootstrapSettings:
    """Number of resamples, seed and confidence level of the percentile intervals."""

    resamples: int = DEFAULT_RESAMPLES
    seed: int = 0
    confidence: float = DEFAULT_CONFIDENCE

    def __post_init__(self) -> None:
        """At least one resample, a non-negative seed, confidence in (0, 1)."""
        if self.resamples < 1 or self.seed < 0 or not 0.0 < self.confidence < 1.0:
            msg = "bootstrap needs resamples >= 1, seed >= 0 and confidence in (0, 1)"
            raise InvariantViolationError(msg)


@dataclass(frozen=True, slots=True)
class Interval:
    """A percentile interval and the number of resamples it was computed from."""

    low: float
    high: float
    valid_resamples: int

    def to_dict(self) -> dict[str, float | int]:
        """JSON form."""
        return {"low": self.low, "high": self.high, "valid_resamples": self.valid_resamples}


def category(item: ScoredDecision) -> int:
    """Category 0..7 = 2 x cell (TP, FN, FP, TN) + parse failure."""
    return 2 * cell_index(is_attack=item.is_attack, escalated=item.escalated) + int(
        item.parse_failed
    )


def category_counts(decisions: Sequence[ScoredDecision]) -> Counts:
    """Counts of the eight categories."""
    counts = np.zeros(CATEGORIES, dtype=np.int64)
    for item in decisions:
        counts[category(item)] += 1
    return counts


def _safe_ratio(numerator: Counts, denominator: Counts) -> Floats:
    out = np.full(numerator.shape, np.nan, dtype=np.float64)
    np.divide(numerator, denominator, out=out, where=denominator > 0)
    return out


def rates_from_counts(counts: Counts) -> dict[str, Floats]:
    """Every rate metric for each row of a `(rows, 8)` count matrix; NaN where undefined."""
    cells = counts[:, 0::2] + counts[:, 1::2]
    tp, fn, fp, tn = (cells[:, index] for index in range(4))
    parse = counts[:, 1::2].sum(axis=1)
    n = cells.sum(axis=1)
    return {
        "fnr": _safe_ratio(fn, tp + fn),
        "escalation_rate": _safe_ratio(tp + fp, n),
        "precision": _safe_ratio(tp, tp + fp),
        "recall": _safe_ratio(tp, tp + fn),
        "f1": _safe_ratio(2 * tp, 2 * tp + fp + fn),
        "fpr": _safe_ratio(fp, fp + tn),
        "parse_failure_rate": _safe_ratio(parse, n),
    }


def percentile_intervals(
    samples: Mapping[str, Floats], confidence: float
) -> dict[str, Interval | None]:
    """Percentile interval per metric over its defined (non-NaN) resamples."""
    alpha = 1.0 - confidence
    out: dict[str, Interval | None] = {}
    for name, values in samples.items():
        valid = values[~np.isnan(values)]
        if valid.size == 0:
            out[name] = None
            continue
        low, high = np.quantile(valid, [alpha / 2.0, 1.0 - alpha / 2.0])
        out[name] = Interval(float(low), float(high), int(valid.size))
    return out


def _empty() -> dict[str, Interval | None]:
    return dict.fromkeys(RATE_NAMES)


def _shares(counts: Counts) -> Floats:
    return counts.astype(np.float64) / float(counts.sum())


def alert_bootstrap(
    decisions: Sequence[ScoredDecision], settings: BootstrapSettings | None = None
) -> dict[str, Interval | None]:
    """Alert-level percentile intervals for every rate metric (None for an empty input)."""
    settings = settings or BootstrapSettings()
    counts = category_counts(decisions)
    n = int(counts.sum())
    if n == 0:
        return _empty()
    rng = np.random.default_rng(settings.seed)
    draws = rng.multinomial(n, _shares(counts), size=settings.resamples)
    return percentile_intervals(rates_from_counts(draws), settings.confidence)


def _by_scenario(decisions: Sequence[ScoredDecision]) -> Counts:
    groups: dict[str, list[ScoredDecision]] = {}
    for item in decisions:
        groups.setdefault(item.scenario_id, []).append(item)
    return np.stack([category_counts(groups[name]) for name in sorted(groups)])


def cluster_bootstrap(
    decisions: Sequence[ScoredDecision], settings: BootstrapSettings | None = None
) -> dict[str, Interval | None]:
    """Scenario-clustered percentile intervals (scenarios, then alerts within them)."""
    settings = settings or BootstrapSettings()
    if not decisions:
        return _empty()
    per_scenario = _by_scenario(decisions)
    scenarios = per_scenario.shape[0]
    rng = np.random.default_rng(settings.seed)
    picks = rng.integers(0, scenarios, size=(settings.resamples, scenarios))
    draws = np.zeros((settings.resamples, CATEGORIES), dtype=np.int64)
    for index in range(scenarios):
        times = (picks == index).sum(axis=1)
        counts = per_scenario[index]
        draws += rng.multinomial(times * int(counts.sum()), _shares(counts))
    return percentile_intervals(rates_from_counts(draws), settings.confidence)
