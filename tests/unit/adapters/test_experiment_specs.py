"""Experiment spec files: the documented format loads; malformed specs are refused."""

from __future__ import annotations

from pathlib import Path

import pytest

from triagebench.adapters.config.experiments import load_experiment
from triagebench.domain.errors import ConfigurationError, NotFoundError
from triagebench.domain.experiment import AlertSet

pytestmark = pytest.mark.unit

PLAN_EXAMPLE = """\
name: e1_published_baselines
description: Published strategies x two model sizes
alert_set: dev_sample        # dev_sample | test_sample (test needs --confirm-test)
limit: 20                    # optional: first N alerts of the frozen order
models: [llama3.2:3b, qwen3:1.7b]
seeds: [0]
temperatures: [null]         # null = strategy default
flags: {lenient_arguments: true}
max_attempts: 2              # infrastructure retries per pair
default_seconds_per_alert: 600   # estimate fallback when nothing was measured
configs:
  - strategy: react
  - strategy: react
    label: react-steps4
    overrides: {max_steps: 4}
  - strategy: escalate_all
    models: [none]           # per-config override of models / seeds / temperatures
"""

MINIMAL = """\
name: tiny
alert_set: test_sample
models: [m1]
default_seconds_per_alert: 1.5
configs: [{strategy: direct}]
"""


def _write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "spec.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def test_the_plan_example_loads_and_expands(tmp_path: Path) -> None:
    experiment = load_experiment(_write(tmp_path, PLAN_EXAMPLE))
    assert experiment.name == "e1_published_baselines"
    assert experiment.alert_set is AlertSet.DEV_SAMPLE
    assert (experiment.limit, experiment.max_attempts) == (20, 2)
    assert dict(experiment.flags) == {"lenient_arguments": True}
    assert [c.label for c in experiment.configs] == ["react", "react-steps4", "escalate_all"]
    runs = experiment.expand()
    assert [(r.label, r.model) for r in runs] == [
        ("react", "llama3.2:3b"),
        ("react", "qwen3:1.7b"),
        ("react-steps4", "llama3.2:3b"),
        ("react-steps4", "qwen3:1.7b"),
        ("escalate_all", "none"),
    ]
    assert len(experiment.experiment_id) == 16


def test_defaults_apply_to_a_minimal_spec(tmp_path: Path) -> None:
    experiment = load_experiment(_write(tmp_path, MINIMAL))
    assert experiment.alert_set is AlertSet.TEST_SAMPLE
    assert (experiment.seeds, experiment.temperatures) == ((0,), (None,))
    assert (experiment.limit, experiment.max_attempts, dict(experiment.flags)) == (None, 2, {})


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ("extra: 1\n", "extra"),
        ("limit: 0\n", "limit"),
        ("max_attempts: 0\n", "max_attempts"),
        ("flags: {strict: true}\n", "strict"),
        ("flags: {lenient_arguments: 'yes'}\n", "lenient_arguments"),
        ("configs: [{strategy: direct}, {strategy: direct}]\n", "unique"),
        ("configs: [{strategy: direct, models: []}]\n", "models"),
        ("temperatures: [3.0]\n", "temperatures"),
        ("alert_set: everything\n", "alert_set"),
    ],
)
def test_malformed_specs_are_configuration_errors(
    tmp_path: Path, change: str, message: str
) -> None:
    lines = [
        line
        for line in MINIMAL.splitlines(keepends=True)
        if not line.startswith(change.split(":", maxsplit=1)[0] + ":")
    ]
    with pytest.raises(ConfigurationError, match=message):
        load_experiment(_write(tmp_path, "".join(lines) + change))


def test_missing_spec_file(tmp_path: Path) -> None:
    with pytest.raises(NotFoundError):
        load_experiment(tmp_path / "absent.yaml")
