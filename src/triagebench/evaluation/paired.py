"""Paired comparisons: exact McNemar test and Holm-Bonferroni correction (ADR 0020).

Two configurations are compared on the alerts both decided. Each alert gives one pair of
binary outcomes; only discordant pairs carry information:

- `b`: configuration A "succeeds" and B "fails" on the alert,
- `c`: A fails and B succeeds.

Under the null hypothesis (both configurations have the same success probability) a
discordant pair is equally likely to fall either way, so `b ~ Binomial(b + c, 1/2)`. The exact
two-sided p-value is `min(1, 2 * P(X <= min(b, c)))`, computed with `math.comb` in exact
integer arithmetic. Without discordant pairs there is no evidence of a difference: p = 1.

Which question each pairing answers (`docs/metrics.md`):

- `CORRECTNESS` (all paired alerts, success = decision matches the label): do the two
  configurations differ in accuracy?
- `FALSE_DISMISSAL` (paired *attack* alerts only, success = escalated): do they differ in
  false-negative rate? This is the pre-registered confirmatory test, because FNR is the
  primary metric.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

from triagebench.domain.errors import InvariantViolationError
from triagebench.evaluation.metrics import ScoredDecision, ratio


class PairingMode(StrEnum):
    """What counts as a success when pairing two configurations per alert."""

    CORRECTNESS = "correctness"
    FALSE_DISMISSAL = "false_dismissal"


def mcnemar_exact(b: int, c: int) -> float:
    """Exact two-sided McNemar p-value for discordant counts `b` and `c`.

    Raises:
        InvariantViolationError: If a count is negative.
    """
    if b < 0 or c < 0:
        raise InvariantViolationError("discordant counts must be >= 0")
    n = b + c
    if n == 0:
        return 1.0
    tail = sum(math.comb(n, i) for i in range(min(b, c) + 1))
    # Exact integers until the single (correctly rounded) int / int division.
    return min(1.0, (2 * tail) / (1 << n))


def holm_adjust(p_values: Sequence[float]) -> tuple[float, ...]:
    """Holm-Bonferroni adjusted p-values, in the input order.

    With the raw p-values sorted ascending, p_(1) <= ... <= p_(m), the adjusted value of the
    i-th is `max over j <= i of min(1, (m - j + 1) * p_(j))`. Reject at family-wise level
    alpha exactly where the adjusted p-value is <= alpha.

    Raises:
        InvariantViolationError: If a p-value is outside [0, 1].
    """
    if any(not 0.0 <= p <= 1.0 for p in p_values):
        raise InvariantViolationError("p-values must be in [0, 1]")
    m = len(p_values)
    order = sorted(range(m), key=lambda index: (p_values[index], index))
    adjusted = [0.0] * m
    running = 0.0
    for rank, index in enumerate(order):
        running = max(running, min(1.0, (m - rank) * p_values[index]))
        adjusted[index] = running
    return tuple(adjusted)


@dataclass(frozen=True, slots=True)
class PairedCounts:
    """The 2 x 2 table of paired outcomes (A success/failure x B success/failure)."""

    both: int
    only_a: int
    only_b: int
    neither: int

    @property
    def pairs(self) -> int:
        """Paired alerts in the table."""
        return self.both + self.only_a + self.only_b + self.neither

    @property
    def p_value(self) -> float:
        """Exact McNemar p-value on the discordant cells (b = only_a, c = only_b)."""
        return mcnemar_exact(self.only_a, self.only_b)

    @property
    def success_a(self) -> float | None:
        """Share of pairs where A succeeds (None without pairs)."""
        return ratio(self.both + self.only_a, self.pairs)

    @property
    def success_b(self) -> float | None:
        """Share of pairs where B succeeds (None without pairs)."""
        return ratio(self.both + self.only_b, self.pairs)


def _success(item: ScoredDecision, mode: PairingMode) -> bool:
    return item.correct if mode is PairingMode.CORRECTNESS else item.escalated


def paired_counts(
    a: Sequence[ScoredDecision], b: Sequence[ScoredDecision], mode: PairingMode
) -> PairedCounts:
    """Pair two configurations by alert id and count the 2 x 2 table.

    Only alerts decided by both are paired; `FALSE_DISMISSAL` keeps attack alerts only.

    Raises:
        InvariantViolationError: If a configuration decided the same alert twice, or the two
            configurations disagree on an alert's label.
    """
    left, right = _index(a), _index(b)
    cells = [0, 0, 0, 0]
    for alert_id in sorted(left.keys() & right.keys()):
        x, y = left[alert_id], right[alert_id]
        if x.is_attack != y.is_attack:
            raise InvariantViolationError(f"alert {alert_id} has two different labels")
        if mode is PairingMode.FALSE_DISMISSAL and not x.is_attack:
            continue
        sx, sy = _success(x, mode), _success(y, mode)
        cells[(0 if sy else 1) if sx else (2 if sy else 3)] += 1
    return PairedCounts(*cells)


def _index(decisions: Sequence[ScoredDecision]) -> dict[str, ScoredDecision]:
    out: dict[str, ScoredDecision] = {}
    for item in decisions:
        if item.alert_id in out:
            raise InvariantViolationError(f"alert {item.alert_id} is decided twice")
        out[item.alert_id] = item
    return out
