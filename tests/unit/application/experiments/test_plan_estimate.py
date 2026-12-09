"""Work planning (resume rule, ordering, limit) and the time estimate."""

from __future__ import annotations

from typing import Any

import pytest

from tests.contracts.results import decision_record
from tests.fakes_experiments import (
    DEV_ALERTS,
    InMemoryResultsStore,
    ListAlertSets,
    make_experiment,
)
from triagebench.application.experiments.estimate import Estimate, EstimateRow, ExperimentPlanner
from triagebench.application.experiments.plan import ordered_configs, select_alerts
from triagebench.application.experiments.spec import Experiment, ExperimentConfig
from triagebench.domain.errors import ConfigurationError, NotFoundError
from triagebench.domain.experiment import AlertSet, DecisionRecord, RunConfig
from triagebench.domain.triage import ForcedCause, TriageDecision

pytestmark = pytest.mark.unit

SETS = ListAlertSets({AlertSet.DEV_SAMPLE: DEV_ALERTS})


def _record(
    experiment: Experiment,
    config: RunConfig,
    alert_id: str,
    **changes: Any,  # noqa: ANN401 - record fields of mixed types
) -> DecisionRecord:
    defaults: dict[str, Any] = {
        "experiment_id": experiment.experiment_id,
        "config_id": config.config_id,
        "config_label": config.label,
        "strategy": config.strategy,
        "model": config.model,
        "forced": False,
        "forced_cause": None,
        "decision": TriageDecision.DISMISS,
        "seconds": 10.0,
    }
    return decision_record(alert_id, **(defaults | changes))


def _infra(
    experiment: Experiment, config: RunConfig, alert_id: str, attempt: int
) -> DecisionRecord:
    return _record(
        experiment,
        config,
        alert_id,
        attempt=attempt,
        forced=True,
        forced_cause=ForcedCause.INFRASTRUCTURE,
        decision=TriageDecision.ESCALATE,
        seconds=600.0,
    )


def test_ordered_configs_groups_by_model_in_first_use_order() -> None:
    configs = (
        RunConfig("a", "m2"),
        RunConfig("b", "m1"),
        RunConfig("c", "m2"),
        RunConfig("d", "none"),
    )
    assert [c.strategy for c in ordered_configs(configs)] == ["a", "c", "b", "d"]


def test_select_alerts_applies_the_limit_and_rejects_a_larger_one() -> None:
    assert select_alerts(make_experiment(limit=2), SETS) == DEV_ALERTS[:2]
    assert select_alerts(make_experiment(), SETS) == DEV_ALERTS
    with pytest.raises(ConfigurationError, match="exceeds"):
        select_alerts(make_experiment(limit=9), SETS)
    with pytest.raises(NotFoundError):
        select_alerts(make_experiment(alert_set=AlertSet.TEST_SAMPLE), SETS)


def test_plan_skips_complete_pairs_and_retries_infrastructure_up_to_max_attempts() -> None:
    experiment = make_experiment(models=("m1", "m2"), max_attempts=2)
    m1, _ = experiment.expand()
    store = InMemoryResultsStore()
    store.append(_record(experiment, m1, "a-1"))
    store.append(_infra(experiment, m1, "a-2", 1))
    store.append(_infra(experiment, m1, "a-3", 1))
    store.append(_infra(experiment, m1, "a-3", 2))
    plan = ExperimentPlanner(SETS, store).plan(experiment)
    m1_pending = [(p.alert_id, p.attempt) for p in plan.pending if p.config == m1]
    assert m1_pending == [("a-2", 2), ("a-4", 1)]
    assert [p.config.model for p in plan.pending] == ["m1"] * 2 + ["m2"] * 4
    status = plan.statuses[0]
    assert (status.total, status.complete, status.pending) == (4, 2, 2)
    assert (status.retries, status.exhausted) == (1, 1)
    assert (plan.total_pairs, plan.complete_pairs) == (8, 2)
    assert plan.alert_set_hash == SETS.content_hash(AlertSet.DEV_SAMPLE)


def test_estimate_uses_measured_means_of_same_strategy_and_model_else_the_default() -> None:
    experiment = make_experiment(
        models=("m1", "m2"),
        configs=(ExperimentConfig("react"), ExperimentConfig("react", label="r4")),
    )
    other = make_experiment(name="older", models=("m1",))
    old_config = other.expand()[0]
    store = InMemoryResultsStore()
    store.append(_record(other, old_config, "a-1", seconds=30.0))
    store.append(_record(other, old_config, "a-2", seconds=50.0))
    store.append(_infra(other, old_config, "a-3", 1))  # retryable: excluded from the mean
    estimate = ExperimentPlanner(SETS, store).estimate(experiment)
    by_label_model = {(r.config.label, r.config.model): r for r in estimate.rows}
    measured = by_label_model[("react", "m1")]
    assert (measured.seconds_per_alert, measured.measured, measured.samples) == (40.0, True, 2)
    assert by_label_model[("r4", "m1")].seconds_per_alert == 40.0
    default = by_label_model[("react", "m2")]
    assert (default.seconds_per_alert, default.measured) == (60.0, False)
    assert estimate.remaining_pairs == 16
    assert estimate.total_pairs == 16
    assert estimate.total_seconds == 8 * 40.0 + 8 * 60.0


def test_estimate_threshold() -> None:
    row = EstimateRow(
        RunConfig("react", "m1"), remaining=48, seconds_per_alert=600.0, measured=False
    )
    estimate = Estimate("0123456789abcdef", (row,), 48)
    assert estimate.total_hours == 8.0
    assert not estimate.exceeds(8)
    assert estimate.exceeds(7.99)


def test_pending_pairs_are_model_blocks_then_alert_major() -> None:
    # Issue 6 (ADR 0021): each model loads once; within it, all configs of one alert run
    # back to back (shared prompt prefix, complete pairs if interrupted).
    experiment = make_experiment(
        models=("m1", "m2"),
        configs=(ExperimentConfig("react"), ExperimentConfig("cove")),
        limit=2,
    )
    plan = ExperimentPlanner(SETS, InMemoryResultsStore()).plan(experiment)
    order = [(p.config.model, p.alert_id, p.config.strategy) for p in plan.pending]
    assert order == [
        ("m1", "a-1", "react"),
        ("m1", "a-1", "cove"),
        ("m1", "a-2", "react"),
        ("m1", "a-2", "cove"),
        ("m2", "a-1", "react"),
        ("m2", "a-1", "cove"),
        ("m2", "a-2", "react"),
        ("m2", "a-2", "cove"),
    ]


def test_alert_major_order_survives_resume() -> None:
    experiment = make_experiment(
        configs=(ExperimentConfig("react"), ExperimentConfig("cove")), limit=2
    )
    react, cove = experiment.expand()
    store = InMemoryResultsStore()
    store.append(_record(experiment, react, "a-1"))
    store.append(_record(experiment, cove, "a-2"))
    plan = ExperimentPlanner(SETS, store).plan(experiment)
    assert [(p.alert_id, p.config.strategy) for p in plan.pending] == [
        ("a-1", "cove"),
        ("a-2", "react"),
    ]
    assert [s.pending for s in plan.statuses] == [1, 1]
