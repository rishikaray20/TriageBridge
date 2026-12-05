from __future__ import annotations

import pytest

from tests.fakes_evaluation import scored
from triagebench.evaluation.bootstrap import BootstrapSettings
from triagebench.evaluation.breakdowns import (
    BreakdownRow,
    breakdown,
    by_attack_step,
    by_config,
    by_rule_group,
    by_scenario,
    by_size_band,
    macro_average,
)
from triagebench.evaluation.metrics import ScoredDecision

pytestmark = pytest.mark.unit

DATA = [
    scored("a1", attack=True, escalated=False, step="dirb", scenario="s1"),
    scored("a2", attack=True, escalated=True, step="dirb", scenario="s1"),
    scored("a3", attack=True, escalated=True, step="wpscan", scenario="s2", model="m-large"),
    scored("b1", attack=False, escalated=True, scenario="s2", model="m-large"),
    scored("b2", attack=False, escalated=False, scenario="s2", config="cfg-b"),
]


def _fnr(rows: tuple[BreakdownRow, ...]) -> dict[str, float | None]:
    return {row.group: row.summary.confusion.fnr for row in rows}


def test_by_scenario_and_macro_average() -> None:
    rows = breakdown(DATA, by_scenario())
    # s1: FN 1 of 2 attacks -> 0.5; s2: FN 0 of 1 attack -> 0.0; macro = 0.25.
    assert _fnr(rows) == {"s1": 0.5, "s2": 0.0}
    assert macro_average(rows, "fnr") == pytest.approx(0.25)
    # s1 has no benign alert: FPR undefined there, so the macro FPR uses s2 only (1 / 2).
    assert macro_average(rows, "fpr") == pytest.approx(0.5)
    assert macro_average((), "fnr") is None


def test_by_rule_group_counts_an_alert_in_each_group() -> None:
    groups = {"a1": ("web", "attack"), "a2": ("web",), "a3": (), "b1": ("dns",)}
    rows = breakdown(DATA, by_rule_group(groups))
    sizes = {row.group: row.summary.confusion.n for row in rows}
    # b2 has no metadata -> (unknown); a3 has no groups -> (none).
    assert sizes == {"(none)": 1, "(unknown)": 1, "attack": 1, "dns": 1, "web": 2}
    assert [row.group for row in rows] == sorted(sizes)


def test_by_attack_step_uses_label_then_override() -> None:
    rows = breakdown(DATA, by_attack_step())
    assert _fnr(rows) == {"(benign)": None, "dirb": 0.5, "wpscan": 0.0}
    overridden = breakdown(DATA, by_attack_step({"a1": "recon"}))
    assert _fnr(overridden) == {"(benign)": None, "dirb": 0.0, "recon": 1.0, "wpscan": 0.0}


def test_attack_without_step_is_unknown() -> None:
    plain = ScoredDecision("a", "lab", "cfg-a", "m-small", is_attack=True, escalated=True)
    assert [row.group for row in breakdown([plain], by_attack_step())] == ["(unknown)"]


def test_by_size_band_and_config() -> None:
    bands = {"m-small": "small"}
    sizes = {row.group: row.summary.confusion.n for row in breakdown(DATA, by_size_band(bands))}
    assert sizes == {"(unknown)": 2, "small": 3}
    configs = {row.group for row in breakdown(DATA, by_config())}
    assert configs == {"cfg-a", "cfg-b"}


def test_breakdown_with_intervals_and_json() -> None:
    rows = breakdown(DATA, by_scenario(), BootstrapSettings(resamples=200, seed=3))
    body = rows[0].to_dict()
    assert body["group"] == "s1"
    intervals = body["intervals"]
    assert isinstance(intervals, dict)
    assert intervals["fpr"] is None  # no benign alert in s1
    assert set(intervals["fnr"]) == {"low", "high", "valid_resamples"}
    assert "intervals" not in breakdown(DATA, by_scenario())[0].to_dict()
