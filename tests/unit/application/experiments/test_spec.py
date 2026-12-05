"""Experiment invariants, canonical id and expansion into RunConfigs."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest

from tests.fakes_experiments import make_experiment
from triagebench.application.experiments.spec import Experiment, ExperimentConfig
from triagebench.domain.errors import InvariantViolationError
from triagebench.domain.experiment import AlertSet, RunConfig, canonical_hash

pytestmark = pytest.mark.unit


def _published() -> Experiment:
    return Experiment(
        name="e1",
        alert_set=AlertSet.DEV_SAMPLE,
        models=("m1", "m2"),
        seeds=(0, 1),
        temperatures=(None,),
        configs=(
            ExperimentConfig("react"),
            ExperimentConfig("react", label="react-steps4", overrides={"max_steps": 4}),
            ExperimentConfig("escalate_all", models=("none",)),
        ),
        default_seconds_per_alert=600,
        flags={"lenient_arguments": True},
    )


def test_expand_is_cartesian_per_config_with_overrides() -> None:
    runs = _published().expand()
    assert len(runs) == 2 * 2 + 2 * 2 + 1 * 2
    assert runs[0] == RunConfig("react", "m1", 0, None, {}, "react")
    assert runs[1] == RunConfig("react", "m1", 1, None, {}, "react")
    assert runs[4].label == "react-steps4"
    assert dict(runs[4].overrides) == {"max_steps": 4}
    assert [r.model for r in runs[-2:]] == ["none", "none"]
    assert _published().models_used() == ("m1", "m2", "none")


def test_experiment_id_is_the_canonical_hash_prefix_and_defaults_are_normalised() -> None:
    experiment = _published()
    assert experiment.experiment_id == canonical_hash(experiment.to_canonical_dict())[:16]
    explicit = replace(
        experiment,
        configs=(replace(experiment.configs[0], label="react"), *experiment.configs[1:]),
    )
    assert explicit.experiment_id == experiment.experiment_id
    assert replace(experiment, limit=5).experiment_id != experiment.experiment_id
    canonical = experiment.to_canonical_dict()
    assert canonical["alert_set"] == "dev_sample"
    assert canonical["flags"] == {"lenient_arguments": True}


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"name": " "}, "name"),
        ({"configs": ()}, "at least one config"),
        ({"limit": 0}, "limit"),
        ({"max_attempts": 0}, "max_attempts"),
        ({"default_seconds_per_alert": 0.0}, "default_seconds"),
        ({"models": ()}, "must not be empty"),
        ({"models": ("m1", " ")}, "blank"),
        ({"seeds": (1, 1)}, "repeated"),
        ({"temperatures": (2.5,)}, "temperatures"),
        ({"flags": {"strict": True}}, "unknown experiment flag"),
        ({"flags": {"lenient_arguments": "yes"}}, "must be bool"),
        ({"configs": (ExperimentConfig("react"), ExperimentConfig("react"))}, "unique"),
        ({"configs": (ExperimentConfig("react", models=()),)}, "must not be empty"),
    ],
)
def test_invalid_experiments_are_rejected(
    changes: dict[str, Any],  # Any: field overrides of mixed types
    message: str,
) -> None:
    with pytest.raises(InvariantViolationError, match=message):
        replace(make_experiment(), **changes)


def test_config_needs_a_strategy_and_defaults_its_label() -> None:
    with pytest.raises(InvariantViolationError):
        ExperimentConfig(" ")
    config = ExperimentConfig("react", overrides={"a": [1]})
    assert config.label == "react"
    assert config.to_canonical_dict()["overrides"] == {"a": [1]}
