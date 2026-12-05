from __future__ import annotations

import math

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from tests.builders import label
from tests.fakes_evaluation import cells, record, scored
from triagebench.domain.errors import InvariantViolationError
from triagebench.domain.triage import ForcedCause
from triagebench.evaluation.metrics import (
    RATE_NAMES,
    Confusion,
    Distribution,
    ScoredDecision,
    quantile,
    summarise,
)

pytestmark = pytest.mark.unit

PROPERTY = settings(deadline=None, database=None, max_examples=60)
PLANS = st.lists(st.tuples(st.booleans(), st.booleans()), max_size=60)


def _from_plan(plan: list[tuple[bool, bool]]) -> list[ScoredDecision]:
    return [
        scored(f"a-{i}", attack=attack, escalated=escalated)
        for i, (attack, escalated) in enumerate(plan)
    ]


def test_hand_computed_fixture() -> None:
    # TP = 6, FN = 2, FP = 3, TN = 9; n = 20, attacks = 8, benign = 12, escalated = 9.
    counts = Confusion.of(cells(6, 2, 3, 9))
    assert (counts.tp, counts.fn, counts.fp, counts.tn) == (6, 2, 3, 9)
    assert counts.fnr == pytest.approx(2 / 8)  # FN / (TP + FN) = 0.25
    assert counts.recall == pytest.approx(6 / 8)  # TP / (TP + FN) = 0.75
    assert counts.precision == pytest.approx(6 / 9)  # TP / (TP + FP) = 0.6667
    assert counts.f1 == pytest.approx(12 / 17)  # 2TP / (2TP + FP + FN) = 12 / 17 = 0.7059
    assert counts.fpr == pytest.approx(3 / 12)  # FP / (FP + TN) = 0.25
    assert counts.escalation_rate == pytest.approx(9 / 20)  # (TP + FP) / n = 0.45


def test_f1_equals_harmonic_mean_when_both_defined() -> None:
    counts = Confusion(6, 2, 3, 9)
    p, r = 6 / 9, 6 / 8
    assert counts.f1 == pytest.approx(2 * p * r / (p + r))


def test_empty_denominators_give_none() -> None:
    empty = Confusion()
    assert all(
        value is None
        for value in (
            empty.fnr,
            empty.recall,
            empty.precision,
            empty.f1,
            empty.fpr,
            empty.escalation_rate,
        )
    )
    only_benign_dismissed = Confusion(tn=4)
    assert only_benign_dismissed.fnr is None
    assert only_benign_dismissed.precision is None
    assert only_benign_dismissed.f1 is None  # no attack and no escalation
    assert only_benign_dismissed.fpr == 0.0
    all_missed = Confusion(fn=3)
    assert all_missed.precision is None
    assert all_missed.f1 == 0.0  # 2*0 / (0 + 0 + 3)


def test_confusion_rejects_negative_counts() -> None:
    with pytest.raises(InvariantViolationError):
        Confusion(tp=-1)


def test_quantile_type_7_by_hand() -> None:
    values = [10.0, 20.0, 30.0, 40.0, 100.0]
    # p50: h = 4 * 0.5 = 2 -> x[2] = 30.
    assert quantile(values, 0.5) == 30.0
    # p95: h = 4 * 0.95 = 3.8 -> x[3] + 0.8 * (x[4] - x[3]) = 40 + 0.8 * 60 = 88.
    assert quantile(values, 0.95) == pytest.approx(88.0)
    assert quantile([7.0], 0.95) == 7.0
    with pytest.raises(InvariantViolationError):
        quantile([], 0.5)
    with pytest.raises(InvariantViolationError):
        quantile([1.0], 1.5)


def test_distribution_by_hand_and_empty() -> None:
    dist = Distribution.of([100.0, 40.0, 10.0, 30.0, 20.0])
    assert dist.mean == pytest.approx(40.0)  # 200 / 5
    assert dist.p50 == 30.0
    assert dist.p95 == pytest.approx(88.0)
    assert Distribution.of([]) == Distribution(None, None, None)


def test_summarise_counts_cost_parse_and_infrastructure() -> None:
    rows = [
        scored("a", attack=True, escalated=True, tokens=100, seconds=1.0, parse_failed=True),
        scored("b", attack=True, escalated=False, tokens=300, seconds=3.0),
        scored(
            "c",
            attack=False,
            escalated=True,
            tokens=200,
            seconds=2.0,
            forced=ForcedCause.INFRASTRUCTURE,
        ),
        scored("d", attack=False, escalated=False, tokens=400, seconds=4.0),
    ]
    summary = summarise(rows)
    assert summary.parse_failure_rate == pytest.approx(1 / 4)
    assert summary.infrastructure_forced == 1
    assert summary.tokens.mean == pytest.approx(250.0)  # (100 + 300 + 200 + 400) / 4
    assert summary.tokens.p50 == pytest.approx(250.0)  # h = 1.5: 200 + 0.5 * 100
    assert summary.seconds.p95 == pytest.approx(3.85)  # h = 2.85: 3 + 0.85 * 1
    body = summary.to_dict()
    assert body["n"] == 4
    assert body["fnr"] == pytest.approx(0.5)
    assert body["tokens"] == {"mean": 250.0, "p50": 250.0, "p95": pytest.approx(385.0)}
    assert set(RATE_NAMES) <= set(body)


def test_summarise_empty() -> None:
    summary = summarise([])
    assert summary.parse_failure_rate is None
    assert all(value is None for value in summary.rates().values())
    assert summary.to_dict()["seconds"] == {"mean": None, "p50": None, "p95": None}


def test_join_record_and_label() -> None:
    item = ScoredDecision.join(
        record("x", escalate=False, parse_failures=2), label("x", attack=True, step="dirb")
    )
    assert item.false_dismissal
    assert not item.correct
    assert item.attack_step == "dirb"
    assert item.parse_failed
    assert item.tokens == 120
    assert item.seconds == 2.5
    forced = ScoredDecision.join(
        record("y", escalate=True, forced=ForcedCause.INFRASTRUCTURE), label("y", attack=False)
    )
    assert forced.infrastructure_forced
    assert forced.escalated
    assert forced.attack_step is None


def test_join_refuses_foreign_label() -> None:
    with pytest.raises(InvariantViolationError):
        ScoredDecision.join(record("x", escalate=True), label("other", attack=True))


@pytest.mark.parametrize(
    "kwargs",
    [
        {"alert_id": " "},
        {"tokens": -1},
        {"seconds": -0.5},
        {"attack": False, "step": "scan"},
    ],
)
def test_scored_decision_invariants(kwargs: dict[str, object]) -> None:
    base: dict[str, object] = {
        "alert_id": "a",
        "scenario_id": "lab",
        "config_id": "c",
        "model": "m",
        "is_attack": True,
        "escalated": True,
    }
    if "attack" in kwargs:
        base["is_attack"] = kwargs.pop("attack")
        base["attack_step"] = kwargs.pop("step")
    base.update(kwargs)
    with pytest.raises(InvariantViolationError):
        ScoredDecision(**base)  # type: ignore[arg-type]


@PROPERTY
@given(PLANS)
def test_rates_are_in_unit_interval(plan: list[tuple[bool, bool]]) -> None:
    for value in summarise(_from_plan(plan)).rates().values():
        assert value is None or 0.0 <= value <= 1.0


@PROPERTY
@given(st.lists(st.booleans(), min_size=1, max_size=60))
def test_escalate_all_has_fnr_zero_and_escalation_one(attacks: list[bool]) -> None:
    counts = Confusion.of(_from_plan([(attack, True) for attack in attacks]))
    assert counts.escalation_rate == 1.0
    assert counts.fnr == (0.0 if any(attacks) else None)


@PROPERTY
@given(st.lists(st.booleans(), min_size=1, max_size=60).filter(any))
def test_dismiss_all_has_fnr_one_when_attacks_exist(attacks: list[bool]) -> None:
    counts = Confusion.of(_from_plan([(attack, False) for attack in attacks]))
    assert counts.fnr == 1.0
    assert counts.escalation_rate == 0.0


@PROPERTY
@given(PLANS)
def test_recall_plus_fnr_is_one(plan: list[tuple[bool, bool]]) -> None:
    counts = Confusion.of(_from_plan(plan))
    if counts.attacks:
        assert counts.recall is not None
        assert counts.fnr is not None
        assert math.isclose(counts.recall + counts.fnr, 1.0)
