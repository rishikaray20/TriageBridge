from __future__ import annotations

import pytest

from tests.fakes_evaluation import cells
from triagebench.domain.errors import ConfigurationError
from triagebench.evaluation.reweighting import ReweightedRates, reweighted_rates

pytestmark = pytest.mark.unit

# s1: 4 sampled attacks (3 escalated), 4 benign (1 escalated); true prevalence 0.1.
#     TPR = 0.75, FPR = 0.25; ER = 0.1 * 0.75 + 0.9 * 0.25 = 0.3; attack part 0.075.
# s2: 2 attacks (2 escalated), 2 benign (0 escalated); prevalence 0.5.
#     TPR = 1, FPR = 0; ER = 0.5; attack part 0.5.
SAMPLE = cells(3, 1, 1, 3, scenario="s1") + cells(2, 0, 0, 2, scenario="s2")
PREVALENCE = {"s1": 0.1, "s2": 0.5}


def test_equal_scenario_weights_by_hand() -> None:
    out = reweighted_rates(SAMPLE, PREVALENCE)
    assert out.escalation_rate == pytest.approx(0.4)  # (0.3 + 0.5) / 2
    assert out.precision == pytest.approx(0.71875)  # (0.075 + 0.5) / (0.3 + 0.5)
    assert out.to_dict() == {"escalation_rate": out.escalation_rate, "precision": out.precision}


def test_volume_weights_by_hand() -> None:
    out = reweighted_rates(SAMPLE, PREVALENCE, {"s1": 3.0, "s2": 1.0})
    assert out.escalation_rate == pytest.approx(0.35)  # (3 * 0.3 + 0.5) / 4
    assert out.precision == pytest.approx(0.725 / 1.4)  # (3 * 0.075 + 0.5) / (0.9 + 0.5)


def test_sample_prevalence_reproduces_unweighted_metrics() -> None:
    # With pi = sampled share and one scenario, re-weighting changes nothing.
    data = cells(3, 1, 1, 3, scenario="s1")
    out = reweighted_rates(data, {"s1": 0.5})
    assert out.escalation_rate == pytest.approx(4 / 8)
    assert out.precision == pytest.approx(3 / 4)


def test_unsampled_class_with_mass_is_undefined() -> None:
    only_benign = cells(0, 0, 1, 3, scenario="s1")
    assert reweighted_rates(only_benign, {"s1": 0.2}) == ReweightedRates(None, None)
    # Prevalence 0 needs no attacks: ER = FPR = 0.25 and nothing escalated is an attack.
    out = reweighted_rates(only_benign, {"s1": 0.0})
    assert out.escalation_rate == pytest.approx(0.25)
    assert out.precision == 0.0


def test_nothing_escalated_gives_no_precision() -> None:
    out = reweighted_rates(cells(0, 2, 0, 2, scenario="s1"), {"s1": 0.3})
    assert out == ReweightedRates(0.0, None)


def test_empty_input_is_undefined() -> None:
    assert reweighted_rates([], {}) == ReweightedRates(None, None)


@pytest.mark.parametrize(
    ("prevalence", "weights"),
    [
        ({"s1": 0.1}, None),  # s2 missing
        ({"s1": 0.1, "s2": 1.5}, None),
        (PREVALENCE, {"s1": 1.0}),
        (PREVALENCE, {"s1": 1.0, "s2": -1.0}),
    ],
)
def test_invalid_inputs_are_refused(
    prevalence: dict[str, float], weights: dict[str, float] | None
) -> None:
    with pytest.raises(ConfigurationError):
        reweighted_rates(SAMPLE, prevalence, weights)
