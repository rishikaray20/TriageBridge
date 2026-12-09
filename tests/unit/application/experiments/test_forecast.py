"""Cache-aware estimate (issue 5, ADR 0021): replayable pairs cost seconds, not minutes."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest

from tests.contracts.results import decision_record
from tests.fakes_experiments import (
    CAPTURE,
    DEV_ALERTS,
    InMemoryResultsStore,
    ListAlertSets,
    make_experiment,
)
from triagebench.application.experiments.estimate import ExperimentPlanner
from triagebench.application.experiments.forecast import (
    CACHED_SECONDS_PER_ALERT,
    CacheForecast,
    invocation_of,
)
from triagebench.domain.experiment import AlertSet, DecisionRecord
from triagebench.domain.triage import ForcedCause, TriageDecision

pytestmark = pytest.mark.unit

SETS = ListAlertSets({AlertSet.DEV_SAMPLE: DEV_ALERTS})
EARLIER = make_experiment(name="earlier", limit=2)
NOW = make_experiment(name="now")
CONFIG = NOW.expand()[0]


def _done(alert_id: str, **changes: Any) -> DecisionRecord:  # noqa: ANN401 - mixed fields
    fields: dict[str, Any] = {
        "experiment_id": EARLIER.experiment_id,
        "config_id": CONFIG.config_id,
        "config_label": CONFIG.label,
        "strategy": CONFIG.strategy,
        "model": CONFIG.model,
        "run_id": f"inv-1-{CONFIG.config_id}",
        "forced": False,
        "forced_cause": None,
        "decision": TriageDecision.DISMISS,
        "seconds": 600.0,
    }
    return decision_record(alert_id, **(fields | changes))


def _store(*records: DecisionRecord, capture: Any = CAPTURE) -> InMemoryResultsStore:  # noqa: ANN401
    store = InMemoryResultsStore()
    store.save_environment(EARLIER.experiment_id, "inv-1", capture)
    for record in records:
        store.append(record)
    return store


def test_invocation_of_strips_the_config_id() -> None:
    assert invocation_of("20261206T074735Z-ad90680a-8411c80384a71e53") == (
        "20261206T074735Z-ad90680a"
    )


def test_completed_pair_under_the_same_fingerprint_is_cached() -> None:
    forecast = CacheForecast(_store(_done("a-1")), CAPTURE)
    assert forecast.is_cached(CONFIG.config_id, "a-1")
    assert not forecast.is_cached(CONFIG.config_id, "a-2")
    assert not forecast.is_cached("other-config", "a-1")


@pytest.mark.parametrize(
    "changed",
    [
        {"prompt_templates": {"react/system@v3": "f" * 64}},
        {"config_hashes": {"strategies.yaml": "0" * 64, "toolset": "1" * 64}},
        {"model_digests": {"m1": "sha256:2"}},
    ],
)
def test_a_changed_prompt_config_toolset_or_model_is_not_cached(changed: dict[str, Any]) -> None:
    forecast = CacheForecast(_store(_done("a-1")), replace(CAPTURE, **changed))
    assert not forecast.is_cached(CONFIG.config_id, "a-1")


def test_git_sha_does_not_change_the_fingerprint() -> None:
    later = replace(CAPTURE, git_sha="f" * 40, git_dirty=True)
    assert later.response_fingerprint("m1") == CAPTURE.response_fingerprint("m1")
    assert later.reproducibility_key() != CAPTURE.reproducibility_key()


def test_retryable_or_unknown_run_records_are_not_cached() -> None:
    infra = _done(
        "a-1",
        forced=True,
        forced_cause=ForcedCause.INFRASTRUCTURE,
        decision=TriageDecision.ESCALATE,
    )
    orphan = _done("a-2", run_id=f"inv-9-{CONFIG.config_id}")
    forecast = CacheForecast(_store(infra, orphan), CAPTURE)
    assert not forecast.is_cached(CONFIG.config_id, "a-1")
    assert not forecast.is_cached(CONFIG.config_id, "a-2")


def test_estimate_counts_cached_and_live_pairs() -> None:
    store = _store(_done("a-1"), _done("a-2"))
    planner = ExperimentPlanner(SETS, store)
    estimate = planner.estimate(NOW, CacheForecast(store, CAPTURE))
    (row,) = estimate.rows
    assert (row.remaining, row.cached, row.live) == (4, 2, 2)
    assert estimate.cached_pairs == 2
    # live pairs at the measured 600 s, cached pairs at the replay ceiling
    assert row.seconds == pytest.approx(2 * 600.0 + 2 * CACHED_SECONDS_PER_ALERT)
    without = planner.estimate(NOW)
    assert without.rows[0].cached == 0
    assert without.total_seconds == pytest.approx(4 * 600.0)


def test_replayed_records_are_not_live_measurements() -> None:
    store = _store(_done("a-1", seconds=0.4), _done("a-2", seconds=900.0))
    (row,) = ExperimentPlanner(SETS, store).estimate(NOW).rows
    assert (row.samples, row.seconds_per_alert) == (1, 900.0)
