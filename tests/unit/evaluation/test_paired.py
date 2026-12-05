from __future__ import annotations

import itertools

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from tests.fakes_evaluation import scored
from triagebench.domain.errors import InvariantViolationError
from triagebench.evaluation.paired import (
    PairedCounts,
    PairingMode,
    holm_adjust,
    mcnemar_exact,
    paired_counts,
)

pytestmark = pytest.mark.unit

PROPERTY = settings(deadline=None, database=None, max_examples=100)
COUNT = st.integers(min_value=0, max_value=300)


@pytest.mark.parametrize(
    ("b", "c", "expected"),
    [
        (0, 0, 1.0),  # no discordant pairs: no evidence of a difference
        (1, 0, 1.0),  # n = 1: 2 * C(1,0) / 2 = 1
        (5, 0, 0.0625),  # n = 5: 2 * 1 / 32
        (2, 8, 0.109375),  # n = 10: 2 * (1 + 10 + 45) / 1024 = 112 / 1024
        (8, 2, 0.109375),  # symmetric
        (10, 0, 0.001953125),  # 2 / 1024
        (3, 3, 1.0),  # 2 * (1 + 6 + 15 + 20) / 64 = 84 / 64 -> capped at 1
    ],
)
def test_mcnemar_by_hand(b: int, c: int, expected: float) -> None:
    assert mcnemar_exact(b, c) == pytest.approx(expected)


def test_mcnemar_handles_large_counts_exactly() -> None:
    # 2 * P(X <= 0) for n = 3000 underflows to 0.0 in floating point but must not crash.
    assert mcnemar_exact(3_000, 0) == 0.0
    assert mcnemar_exact(1_500, 1_500) == 1.0


def test_mcnemar_rejects_negative_counts() -> None:
    with pytest.raises(InvariantViolationError):
        mcnemar_exact(-1, 2)


def test_holm_by_hand() -> None:
    # Sorted: 0.005 (x4 = 0.02), 0.01 (x3 = 0.03), 0.03 (x2 = 0.06), 0.04 (x1 = 0.04 -> 0.06).
    adjusted = holm_adjust([0.01, 0.04, 0.03, 0.005])
    assert adjusted == pytest.approx((0.03, 0.06, 0.06, 0.02))
    assert holm_adjust([]) == ()
    assert holm_adjust([0.4, 0.6]) == pytest.approx((0.8, 0.8))  # 2 x 0.4, max(0.8, 0.6)


def test_holm_rejects_invalid_p() -> None:
    with pytest.raises(InvariantViolationError):
        holm_adjust([0.5, 1.2])


def test_paired_counts_by_hand() -> None:
    # Alerts: x1 attack A esc B dism; x2 attack A dism B esc; x3 attack both esc;
    # x4 benign A dism B esc; x5 benign both dism; x6 only decided by A (not paired).
    a = [
        scored("x1", attack=True, escalated=True),
        scored("x2", attack=True, escalated=False),
        scored("x3", attack=True, escalated=True),
        scored("x4", attack=False, escalated=False),
        scored("x5", attack=False, escalated=False),
        scored("x6", attack=True, escalated=True),
    ]
    b = [
        scored("x1", attack=True, escalated=False, config="cfg-b"),
        scored("x2", attack=True, escalated=True, config="cfg-b"),
        scored("x3", attack=True, escalated=True, config="cfg-b"),
        scored("x4", attack=False, escalated=True, config="cfg-b"),
        scored("x5", attack=False, escalated=False, config="cfg-b"),
    ]
    # Correctness: A right on x1, x3, x4, x5; B right on x2, x3, x5.
    correct = paired_counts(a, b, PairingMode.CORRECTNESS)
    assert correct == PairedCounts(both=2, only_a=2, only_b=1, neither=0)
    assert correct.success_a == pytest.approx(4 / 5)
    # False dismissal: attacks x1..x3 only; success = escalated.
    dismissal = paired_counts(a, b, PairingMode.FALSE_DISMISSAL)
    assert dismissal == PairedCounts(both=1, only_a=1, only_b=1, neither=0)
    assert dismissal.p_value == 1.0
    assert dismissal.success_b == pytest.approx(2 / 3)


def test_paired_counts_without_pairs() -> None:
    empty = paired_counts([], [], PairingMode.CORRECTNESS)
    assert empty.pairs == 0
    assert empty.success_a is None
    assert empty.p_value == 1.0


def test_paired_counts_rejects_duplicates_and_label_conflicts() -> None:
    once = [scored("x", attack=True, escalated=True)]
    twice = once * 2
    with pytest.raises(InvariantViolationError, match="twice"):
        paired_counts(twice, once, PairingMode.CORRECTNESS)
    conflict = [scored("x", attack=False, escalated=True)]
    with pytest.raises(InvariantViolationError, match="labels"):
        paired_counts(once, conflict, PairingMode.CORRECTNESS)


@PROPERTY
@given(COUNT, COUNT)
def test_mcnemar_p_in_unit_interval_and_symmetric(b: int, c: int) -> None:
    p = mcnemar_exact(b, c)
    assert 0.0 <= p <= 1.0
    assert p == mcnemar_exact(c, b)
    if b == c:
        assert p == 1.0


@PROPERTY
@given(st.lists(st.floats(min_value=0.0, max_value=1.0), max_size=12))
def test_holm_is_conservative_bounded_and_monotone(p_values: list[float]) -> None:
    adjusted = holm_adjust(p_values)
    assert len(adjusted) == len(p_values)
    for raw, adj in zip(p_values, adjusted, strict=True):
        assert raw <= adj <= 1.0
    pairs = sorted(zip(p_values, adjusted, strict=True))
    assert all(x[1] <= y[1] for x, y in itertools.pairwise(pairs))
