"""Test lock: confirmation, first lock, matching and changed environments, post hoc."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta

import pytest

from tests.builders import T0
from tests.fakes_experiments import (
    CAPTURE,
    DEV_ALERTS,
    TEST_ALERTS,
    FixedEnvironmentProbe,
    InMemoryLockStore,
    ListAlertSets,
    make_experiment,
)
from triagebench.application.experiments.lock import TestLock, TestLockService
from triagebench.domain.errors import ConfigurationError, IntegrityError, InvariantViolationError
from triagebench.domain.experiment import AlertSet

pytestmark = pytest.mark.unit

EXPERIMENT = make_experiment(alert_set=AlertSet.TEST_SAMPLE)


def _service(
    probe: FixedEnvironmentProbe, store: InMemoryLockStore, test_alerts: tuple[tuple[str, str], ...]
) -> TestLockService:
    sets = ListAlertSets({AlertSet.DEV_SAMPLE: DEV_ALERTS, AlertSet.TEST_SAMPLE: test_alerts})
    return TestLockService(store, probe, sets, lambda: T0)


def test_first_confirmed_run_writes_the_lock() -> None:
    probe, store = FixedEnvironmentProbe(), InMemoryLockStore()
    permission = _service(probe, store, TEST_ALERTS).authorize(EXPERIMENT, confirm_test=True)
    lock = store.locks[EXPERIMENT.experiment_id]
    assert permission.lock == lock
    assert permission.experiment_id == EXPERIMENT.experiment_id
    assert not permission.post_hoc
    assert lock.reproducibility_key == CAPTURE.reproducibility_key()
    assert lock.git_sha == CAPTURE.git_sha
    assert lock.to_dict()["created_at"] == T0.isoformat()
    assert probe.calls == [("m1",)]


def test_refusals_without_confirmation_or_for_dev_experiments() -> None:
    service = _service(FixedEnvironmentProbe(), InMemoryLockStore(), TEST_ALERTS)
    with pytest.raises(ConfigurationError, match="confirm-test"):
        service.authorize(EXPERIMENT, confirm_test=False)
    with pytest.raises(ConfigurationError, match="no lock needed"):
        service.authorize(make_experiment(), confirm_test=True)


def test_unchanged_environment_is_allowed_and_not_post_hoc() -> None:
    probe, store = FixedEnvironmentProbe(), InMemoryLockStore()
    service = _service(probe, store, TEST_ALERTS)
    first = service.authorize(EXPERIMENT, confirm_test=True)
    probe.capture_value = replace(CAPTURE, git_dirty=True, captured_at=T0 + timedelta(days=1))
    again = service.authorize(EXPERIMENT, confirm_test=True, post_hoc=True)
    assert again == first
    assert not again.post_hoc


def test_changed_environment_is_refused_unless_post_hoc() -> None:
    probe, store = FixedEnvironmentProbe(), InMemoryLockStore()
    _service(probe, store, TEST_ALERTS).authorize(EXPERIMENT, confirm_test=True)
    probe.capture_value = replace(CAPTURE, prompt_templates={"react/system@v3": "f" * 64})
    service = _service(probe, store, TEST_ALERTS)
    with pytest.raises(IntegrityError, match="reproducibility_key"):
        service.authorize(EXPERIMENT, confirm_test=True)
    permission = service.authorize(EXPERIMENT, confirm_test=True, post_hoc=True)
    assert permission.post_hoc
    assert permission.lock == store.locks[EXPERIMENT.experiment_id]


def test_changed_test_sample_is_refused() -> None:
    probe, store = FixedEnvironmentProbe(), InMemoryLockStore()
    _service(probe, store, TEST_ALERTS).authorize(EXPERIMENT, confirm_test=True)
    with pytest.raises(IntegrityError, match="alert_set_hash"):
        _service(probe, store, TEST_ALERTS[:1]).authorize(EXPERIMENT, confirm_test=True)


def test_lock_invariants() -> None:
    with pytest.raises(InvariantViolationError):
        TestLock("", "sha", "key", "hash", T0)
