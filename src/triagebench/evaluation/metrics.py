"""Per-alert scored decisions and the point metrics of ADR 0020.

Positive class = attack; a decision is positive when it is ESCALATE. The four cells are

- TP: attack escalated, FN: attack dismissed (a *false dismissal*),
- FP: benign escalated, TN: benign dismissed.

Every rate whose denominator is zero is `None` (never NaN, never an exception); the
formulas, the `None` rules and worked examples are in `docs/metrics.md`.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from triagebench.domain.errors import InvariantViolationError
from triagebench.domain.experiment import DecisionRecord
from triagebench.domain.ground_truth import GroundTruthLabel
from triagebench.domain.triage import ForcedCause, TriageDecision

# Escalations the strategy did not decide (issue 1, ADR 0021 addendum): a wall-time or
# token budget, a model-server failure, an unparseable reply or an internal error forced
# them. A forced ESCALATE can never be a false dismissal, so these make a strategy look
# safer than it is; metrics are reported with and without them. Gate, challenger, tie and
# no-valid-vote escalations are the strategy's own logic and always count.
SYSTEM_FORCED_CAUSES = frozenset(
    {ForcedCause.BUDGET, ForcedCause.INFRASTRUCTURE, ForcedCause.PARSE, ForcedCause.INTERNAL}
)


@dataclass(frozen=True, slots=True)
class ScoredDecision:
    """One configuration's decision on one alert joined with its ground-truth label."""

    alert_id: str
    scenario_id: str
    config_id: str
    model: str
    is_attack: bool
    escalated: bool
    attack_step: str | None = None
    parse_failed: bool = False
    forced_cause: ForcedCause | None = None
    tokens: int = 0
    seconds: float = 0.0

    def __post_init__(self) -> None:
        """Ids present, cost non-negative, benign alerts carry no attack step."""
        if not self.alert_id.strip() or not self.config_id.strip():
            raise InvariantViolationError("ScoredDecision needs alert and config ids")
        if self.tokens < 0 or self.seconds < 0:
            raise InvariantViolationError("ScoredDecision cost must be >= 0")
        if not self.is_attack and self.attack_step:
            raise InvariantViolationError("a benign ScoredDecision cannot name an attack step")

    @classmethod
    def join(cls, record: DecisionRecord, label: GroundTruthLabel) -> ScoredDecision:
        """Join a results-store record with the label of the same alert.

        Raises:
            InvariantViolationError: If the label belongs to another alert.
        """
        if label.alert_id != record.alert_id:
            msg = f"label {label.alert_id} does not belong to alert {record.alert_id}"
            raise InvariantViolationError(msg)
        return cls(
            alert_id=record.alert_id,
            scenario_id=record.scenario_id,
            config_id=record.config_id,
            model=record.model,
            is_attack=label.is_attack,
            escalated=record.decision is TriageDecision.ESCALATE,
            attack_step=label.attack_step if label.is_attack else None,
            parse_failed=record.parse_failures > 0,
            forced_cause=record.forced_cause,
            tokens=record.prompt_tokens + record.completion_tokens,
            seconds=record.seconds,
        )

    @property
    def correct(self) -> bool:
        """True when the decision matches the label (escalated attack or dismissed benign)."""
        return self.escalated == self.is_attack

    @property
    def false_dismissal(self) -> bool:
        """True for an attack that was dismissed (a false negative)."""
        return self.is_attack and not self.escalated

    @property
    def infrastructure_forced(self) -> bool:
        """True when an infrastructure failure forced the ESCALATE (ADR 0017, 0020)."""
        return self.forced_cause is ForcedCause.INFRASTRUCTURE

    @property
    def system_forced(self) -> bool:
        """True when budget, server, parse or internal failure forced the ESCALATE."""
        return self.forced_cause in SYSTEM_FORCED_CAUSES


def cell_index(*, is_attack: bool, escalated: bool) -> int:
    """Cell of one decision: 0 = TP, 1 = FN, 2 = FP, 3 = TN."""
    if is_attack:
        return 0 if escalated else 1
    return 2 if escalated else 3


def ratio(numerator: int, denominator: int) -> float | None:
    """`numerator / denominator`, or None when the denominator is zero."""
    return numerator / denominator if denominator else None


@dataclass(frozen=True, slots=True)
class Confusion:
    """Confusion counts; ESCALATE is the positive decision, attack the positive class."""

    tp: int = 0
    fn: int = 0
    fp: int = 0
    tn: int = 0

    def __post_init__(self) -> None:
        """Counts are non-negative."""
        if min(self.tp, self.fn, self.fp, self.tn) < 0:
            raise InvariantViolationError("confusion counts must be >= 0")

    @classmethod
    def of(cls, decisions: Iterable[ScoredDecision]) -> Confusion:
        """Count the cells of `decisions`."""
        cells = [0, 0, 0, 0]
        for item in decisions:
            cells[cell_index(is_attack=item.is_attack, escalated=item.escalated)] += 1
        return cls(*cells)

    @property
    def n(self) -> int:
        """All alerts."""
        return self.tp + self.fn + self.fp + self.tn

    @property
    def attacks(self) -> int:
        """Attack alerts (TP + FN)."""
        return self.tp + self.fn

    @property
    def benign(self) -> int:
        """Benign alerts (FP + TN)."""
        return self.fp + self.tn

    @property
    def escalated(self) -> int:
        """Escalated alerts (TP + FP)."""
        return self.tp + self.fp

    @property
    def fnr(self) -> float | None:
        """False-negative rate FN / (TP + FN): the primary metric (None without attacks)."""
        return ratio(self.fn, self.attacks)

    @property
    def recall(self) -> float | None:
        """Recall TP / (TP + FN) = 1 - FNR (None without attacks)."""
        return ratio(self.tp, self.attacks)

    @property
    def precision(self) -> float | None:
        """Precision TP / (TP + FP) (None without escalations)."""
        return ratio(self.tp, self.escalated)

    @property
    def f1(self) -> float | None:
        """F1 = 2TP / (2TP + FP + FN) (None only when there is no attack and no escalation)."""
        return ratio(2 * self.tp, 2 * self.tp + self.fp + self.fn)

    @property
    def fpr(self) -> float | None:
        """False-positive rate FP / (FP + TN) (None without benign alerts)."""
        return ratio(self.fp, self.benign)

    @property
    def escalation_rate(self) -> float | None:
        """Escalated / all alerts: the analyst workload (None without alerts)."""
        return ratio(self.escalated, self.n)


@dataclass(frozen=True, slots=True)
class Distribution:
    """Mean, median and 95th percentile of a per-alert cost (None when empty).

    Percentiles use linear interpolation between order statistics (numpy's default
    `method="linear"`, Hyndman-Fan type 7): `docs/metrics.md` shows the arithmetic.
    """

    mean: float | None
    p50: float | None
    p95: float | None

    @classmethod
    def of(cls, values: Sequence[float]) -> Distribution:
        """Summarise `values`."""
        if not values:
            return cls(None, None, None)
        ordered = sorted(values)
        mean = math.fsum(ordered) / len(ordered)
        return cls(mean, quantile(ordered, 0.5), quantile(ordered, 0.95))


def quantile(ordered: Sequence[float], q: float) -> float:
    """Type-7 quantile of sorted, non-empty `ordered` (h = (n - 1) q, interpolate).

    Raises:
        InvariantViolationError: If `ordered` is empty or `q` is outside [0, 1].
    """
    if not ordered or not 0.0 <= q <= 1.0:
        raise InvariantViolationError("quantile needs values and q in [0, 1]")
    position = (len(ordered) - 1) * q
    low = math.floor(position)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (position - low) * (ordered[high] - ordered[low])


@dataclass(frozen=True, slots=True)
class MetricSummary:
    """Point estimates for one group of scored decisions."""

    confusion: Confusion
    parse_failed: int
    infrastructure_forced: int
    tokens: Distribution
    seconds: Distribution
    system_forced: int = 0

    @property
    def parse_failure_rate(self) -> float | None:
        """Alerts with at least one invalid model reply / all alerts (None when empty)."""
        return ratio(self.parse_failed, self.confusion.n)

    def rates(self) -> dict[str, float | None]:
        """The rate metrics by name (the names used by the bootstrap)."""
        c = self.confusion
        return {
            "fnr": c.fnr,
            "escalation_rate": c.escalation_rate,
            "precision": c.precision,
            "recall": c.recall,
            "f1": c.f1,
            "fpr": c.fpr,
            "parse_failure_rate": self.parse_failure_rate,
        }

    def to_dict(self) -> dict[str, object]:
        """JSON form (None becomes null)."""
        c = self.confusion
        return {
            "n": c.n,
            "attacks": c.attacks,
            "benign": c.benign,
            "tp": c.tp,
            "fn": c.fn,
            "fp": c.fp,
            "tn": c.tn,
            "parse_failed": self.parse_failed,
            "infrastructure_forced": self.infrastructure_forced,
            "system_forced": self.system_forced,
            **self.rates(),
            "tokens": _distribution_dict(self.tokens),
            "seconds": _distribution_dict(self.seconds),
        }


def _distribution_dict(value: Distribution) -> dict[str, float | None]:
    return {"mean": value.mean, "p50": value.p50, "p95": value.p95}


RATE_NAMES = ("fnr", "escalation_rate", "precision", "recall", "f1", "fpr", "parse_failure_rate")


def summarise(decisions: Sequence[ScoredDecision]) -> MetricSummary:
    """Point metrics of `decisions` (an empty sequence gives counts 0 and `None` rates)."""
    return MetricSummary(
        confusion=Confusion.of(decisions),
        parse_failed=sum(1 for item in decisions if item.parse_failed),
        infrastructure_forced=sum(1 for item in decisions if item.infrastructure_forced),
        system_forced=sum(1 for item in decisions if item.system_forced),
        tokens=Distribution.of([float(item.tokens) for item in decisions]),
        seconds=Distribution.of([item.seconds for item in decisions]),
    )
