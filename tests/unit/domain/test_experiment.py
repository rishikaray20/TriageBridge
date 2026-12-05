"""Experiment domain types: run configs, decision records, environment captures."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime

import pytest

from triagebench.domain.errors import InvariantViolationError
from triagebench.domain.experiment import (
    AlertSet,
    DecisionRecord,
    EnvironmentCapture,
    RunConfig,
    canonical_hash,
    latest_attempts,
)
from triagebench.domain.triage import ForcedCause, TriageDecision

pytestmark = pytest.mark.unit

NOW = datetime(2030, 1, 1, tzinfo=UTC)


def _record(**overrides: object) -> DecisionRecord:
    base = DecisionRecord(
        experiment_id="e1",
        config_id="c1",
        config_label="react",
        alert_id="a1",
        scenario_id="s1",
        strategy="react",
        model="m",
        seed=0,
        decision=TriageDecision.DISMISS,
        completed_at=NOW,
    )
    return replace(base, **overrides)  # type: ignore[arg-type]


class TestRunConfig:
    def test_label_defaults_and_id_is_stable(self) -> None:
        config = RunConfig("react", "m", overrides={"max_steps": 4})
        assert config.label == "react"
        assert config.config_id == RunConfig("react", "m", overrides={"max_steps": 4}).config_id
        assert len(config.config_id) == 16
        assert config.overrides["max_steps"] == 4

    def test_every_field_changes_the_id(self) -> None:
        base = RunConfig("react", "m")
        variants = [
            RunConfig("cove", "m"),
            RunConfig("react", "m2"),
            RunConfig("react", "m", seed=1),
            RunConfig("react", "m", temperature=0.7),
            RunConfig("react", "m", overrides={"max_steps": 4}),
            RunConfig("react", "m", label="other"),
        ]
        assert len({base.config_id, *(v.config_id for v in variants)}) == 7

    @pytest.mark.parametrize(
        "kwargs", [{"strategy": " "}, {"model": ""}, {"temperature": -0.1}, {"temperature": 2.5}]
    )
    def test_invariants(self, kwargs: dict[str, object]) -> None:
        args: dict[str, object] = {"strategy": "react", "model": "m", **kwargs}
        with pytest.raises(InvariantViolationError):
            RunConfig(**args)  # type: ignore[arg-type]

    def test_canonical_hash_ignores_key_order(self) -> None:
        assert canonical_hash({"a": 1, "b": [1, 2]}) == canonical_hash({"b": [1, 2], "a": 1})
        assert AlertSet("test_sample") is AlertSet.TEST_SAMPLE


class TestDecisionRecord:
    def test_key_and_retryable(self) -> None:
        record = _record()
        assert record.key == ("e1", "c1", "a1")
        assert not record.retryable
        infra = _record(
            decision=TriageDecision.ESCALATE,
            forced=True,
            forced_cause=ForcedCause.INFRASTRUCTURE,
        )
        assert infra.retryable
        gate = replace(infra, forced_cause=ForcedCause.GATE)
        assert not gate.retryable

    @pytest.mark.parametrize(
        "overrides",
        [
            {"experiment_id": " "},
            {"alert_id": ""},
            {"steps": -1},
            {"tool_errors": -1},
            {"seconds": -0.5},
            {"attempt": 0},
            {"forced": True},
            {"forced_cause": ForcedCause.GATE},
            {"forced": True, "forced_cause": ForcedCause.GATE},
            {"completed_at": datetime(2030, 1, 1)},  # noqa: DTZ001
        ],
    )
    def test_invariants(self, overrides: dict[str, object]) -> None:
        with pytest.raises(InvariantViolationError):
            _record(**overrides)

    def test_latest_attempts_keeps_the_highest_attempt_per_key(self) -> None:
        first = _record(attempt=1, decision=TriageDecision.ESCALATE)
        second = _record(attempt=2)
        other = _record(alert_id="a0")
        latest = latest_attempts([second, first, other])
        assert latest == (other, second)
        assert latest_attempts([]) == ()


class TestEnvironmentCapture:
    def _capture(self, **overrides: object) -> EnvironmentCapture:
        base = EnvironmentCapture(
            captured_at=NOW,
            git_sha="abc",
            git_dirty=False,
            uv_lock_sha256="lock",
            split_hash="split",
            model_digests={"m": "d1"},
            prompt_templates={"react/system@v2": "h"},
            config_hashes={"checklists.yaml": "c"},
            python="3.12",
            platform="win",
            hardware="i3",
        )
        return replace(base, **overrides)  # type: ignore[arg-type]

    def test_round_trip_and_reproducibility_key(self) -> None:
        capture = self._capture()
        body = capture.to_dict()
        assert body["model_digests"] == {"m": "d1"}
        assert body["captured_at"] == NOW.isoformat()
        same = self._capture(captured_at=datetime(2031, 1, 1, tzinfo=UTC), hardware="other")
        assert same.reproducibility_key() == capture.reproducibility_key()

    @pytest.mark.parametrize(
        "overrides",
        [
            {"git_sha": "def"},
            {"uv_lock_sha256": "x"},
            {"split_hash": "x"},
            {"model_digests": {"m": "d2"}},
            {"prompt_templates": {"react/system@v2": "h2"}},
            {"config_hashes": {"checklists.yaml": "c2"}},
        ],
    )
    def test_reproducibility_key_tracks_what_matters(self, overrides: dict[str, object]) -> None:
        assert self._capture(**overrides).reproducibility_key() != (
            self._capture().reproducibility_key()
        )

    def test_naive_time_is_rejected(self) -> None:
        with pytest.raises(InvariantViolationError):
            self._capture(captured_at=datetime(2030, 1, 1))  # noqa: DTZ001
