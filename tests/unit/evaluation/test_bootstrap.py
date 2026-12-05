from __future__ import annotations

import time

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from tests.fakes_evaluation import cells, scored
from triagebench.domain.errors import InvariantViolationError
from triagebench.evaluation.bootstrap import (
    BootstrapSettings,
    Interval,
    alert_bootstrap,
    category,
    category_counts,
    cluster_bootstrap,
    percentile_intervals,
    rates_from_counts,
)
from triagebench.evaluation.metrics import RATE_NAMES, ScoredDecision, summarise

pytestmark = pytest.mark.unit

PROPERTY = settings(deadline=None, database=None, max_examples=25)
FAST = BootstrapSettings(resamples=2_000, seed=11)


def test_category_encoding() -> None:
    # 2 x cell (TP 0, FN 1, FP 2, TN 3) + parse failure.
    assert category(scored("a", attack=True, escalated=True)) == 0
    assert category(scored("a", attack=True, escalated=False, parse_failed=True)) == 3
    assert category(scored("a", attack=False, escalated=True)) == 4
    assert category(scored("a", attack=False, escalated=False, parse_failed=True)) == 7


def test_rates_from_counts_by_hand() -> None:
    # Row 1: TP 6 (1 with parse failure), FN 2, FP 3, TN 9 -> as in test_metrics.
    # Row 2: only 4 TN -> FNR, recall, precision and F1 undefined (NaN).
    counts = np.array([[5, 1, 2, 0, 3, 0, 9, 0], [0, 0, 0, 0, 0, 0, 4, 0]], dtype=np.int64)
    rates = rates_from_counts(counts)
    assert rates["fnr"][0] == pytest.approx(0.25)
    assert rates["precision"][0] == pytest.approx(6 / 9)
    assert rates["f1"][0] == pytest.approx(12 / 17)
    assert rates["parse_failure_rate"][0] == pytest.approx(1 / 20)
    assert np.isnan(rates["fnr"][1])
    assert np.isnan(rates["f1"][1])
    assert rates["fpr"][1] == 0.0


def test_percentile_intervals_by_hand() -> None:
    # Linear quantiles of 0, 1, ..., 100 at 2.5 % and 97.5 % are 2.5 and 97.5.
    samples = {"x": np.arange(101, dtype=np.float64), "y": np.full(3, np.nan)}
    out = percentile_intervals(samples, 0.95)
    interval = out["x"]
    assert interval is not None
    assert (interval.low, interval.high) == pytest.approx((2.5, 97.5))
    assert interval.valid_resamples == 101
    assert out["y"] is None


def test_same_seed_gives_identical_intervals() -> None:
    data = cells(30, 10, 20, 40) + cells(5, 5, 1, 9, scenario="other")
    assert alert_bootstrap(data, FAST) == alert_bootstrap(data, FAST)
    assert cluster_bootstrap(data, FAST) == cluster_bootstrap(data, FAST)
    other = alert_bootstrap(data, BootstrapSettings(resamples=2_000, seed=12))
    assert other != alert_bootstrap(data, FAST)


def test_default_settings_follow_adr_0020() -> None:
    defaults = BootstrapSettings()
    assert (defaults.resamples, defaults.confidence) == (10_000, 0.95)


def test_empty_input_gives_no_intervals() -> None:
    assert alert_bootstrap([]) == dict.fromkeys(RATE_NAMES)
    assert cluster_bootstrap([]) == dict.fromkeys(RATE_NAMES)


def test_degenerate_data_gives_point_interval() -> None:
    data = cells(0, 0, 10, 0)  # escalate-all on benign alerts only
    out = alert_bootstrap(data, FAST)
    assert out["escalation_rate"] == Interval(1.0, 1.0, 2_000)
    assert out["fpr"] == Interval(1.0, 1.0, 2_000)
    assert out["fnr"] is None  # no attacks in any resample


def test_undefined_resamples_are_left_out() -> None:
    data = cells(1, 0, 0, 19)  # one attack in 20: some resamples contain no attack
    out = alert_bootstrap(data, FAST)
    fnr = out["fnr"]
    assert fnr is not None
    assert 0 < fnr.valid_resamples < 2_000
    assert (fnr.low, fnr.high) == (0.0, 0.0)


def test_cluster_bootstrap_is_wider_when_scenarios_differ() -> None:
    data = cells(45, 5, 0, 50, scenario="calm") + cells(10, 40, 0, 50, scenario="hard")
    alert_level = alert_bootstrap(data, FAST)["fnr"]
    clustered = cluster_bootstrap(data, FAST)["fnr"]
    assert alert_level is not None
    assert clustered is not None
    assert clustered.high - clustered.low > alert_level.high - alert_level.low
    # With two scenarios, one resample in four is "calm" twice: FNR near 5 / 50 = 0.1.
    assert clustered.low < 0.2
    assert clustered.high > 0.8


def test_ten_thousand_resamples_over_thousands_of_alerts_are_fast() -> None:
    data = cells(400, 100, 1_500, 3_000) + cells(300, 50, 500, 1_000, scenario="other")
    start = time.perf_counter()
    alert_bootstrap(data, BootstrapSettings(seed=1))
    cluster_bootstrap(data, BootstrapSettings(seed=1))
    assert time.perf_counter() - start < 5.0


@pytest.mark.parametrize(
    ("resamples", "seed", "confidence"), [(0, 0, 0.95), (10, -1, 0.95), (10, 0, 1.0)]
)
def test_settings_are_validated(resamples: int, seed: int, confidence: float) -> None:
    with pytest.raises(InvariantViolationError):
        BootstrapSettings(resamples=resamples, seed=seed, confidence=confidence)


def _plan_data(plan: list[tuple[bool, bool, bool]]) -> list[ScoredDecision]:
    return [
        scored(f"a-{i}", attack=a, escalated=e, parse_failed=p, scenario=f"s{i % 3}")
        for i, (a, e, p) in enumerate(plan)
    ]


PLANS = st.lists(st.tuples(st.booleans(), st.booleans(), st.booleans()), max_size=50)


@PROPERTY
@given(PLANS)
def test_vectorised_rates_match_point_metrics(plan: list[tuple[bool, bool, bool]]) -> None:
    data = _plan_data(plan)
    vector = rates_from_counts(category_counts(data)[np.newaxis, :])
    for name, value in summarise(data).rates().items():
        got = float(vector[name][0])
        assert (value is None and np.isnan(got)) or got == pytest.approx(value)


@PROPERTY
@given(
    st.integers(min_value=1, max_value=40),
    st.integers(min_value=1, max_value=40),
    st.integers(min_value=0, max_value=40),
    st.integers(min_value=0, max_value=40),
)
def test_interval_contains_point_estimate(tp: int, fn: int, fp: int, tn: int) -> None:
    # Escalation rate and FNR are (conditional) binomial proportions whose bootstrap
    # median equals the point estimate, so the 95 % percentile interval contains it.
    data = cells(tp, fn, fp, tn)
    out = alert_bootstrap(data, FAST)
    point = summarise(data).rates()
    for name in ("fnr", "escalation_rate"):
        interval = out[name]
        value = point[name]
        assert interval is not None
        assert value is not None
        assert interval.low - 1e-12 <= value <= interval.high + 1e-12
        assert 0.0 <= interval.low <= interval.high <= 1.0
