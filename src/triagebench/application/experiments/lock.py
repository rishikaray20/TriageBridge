"""Test-split lock (ADR 0019): a test-sample run needs an explicit, recorded permission.

The first confirmed test run of an experiment writes a lock holding the git SHA, the
environment's reproducibility key and the alert-set hash. Later runs are allowed only while
the key and the hash are unchanged; otherwise they are refused unless the caller declares
them post hoc, and the permission (and everything built from it) is marked post hoc.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

import structlog

from triagebench.application.experiments.spec import Experiment
from triagebench.domain.errors import ConfigurationError, IntegrityError, InvariantViolationError
from triagebench.domain.experiment import AlertSet
from triagebench.domain.time import ensure_utc
from triagebench.ports.experiments import AlertSetSource, EnvironmentProbe

log = structlog.get_logger(component="test-lock")


@dataclass(frozen=True, slots=True)
class TestLock:
    """The content of `results/<experiment_id>/test.lock`."""

    __test__ = False  # not a pytest test class

    experiment_id: str
    git_sha: str
    reproducibility_key: str
    alert_set_hash: str
    created_at: datetime

    def __post_init__(self) -> None:
        """Require the ids and hashes; normalise the time."""
        if not all((self.experiment_id, self.reproducibility_key, self.alert_set_hash)):
            raise InvariantViolationError("a test lock needs experiment id, key and set hash")
        object.__setattr__(self, "created_at", ensure_utc(self.created_at, field="created_at"))

    def to_dict(self) -> dict[str, str]:
        """Plain JSON form."""
        return {
            "experiment_id": self.experiment_id,
            "git_sha": self.git_sha,
            "reproducibility_key": self.reproducibility_key,
            "alert_set_hash": self.alert_set_hash,
            "created_at": self.created_at.isoformat(),
        }


@dataclass(frozen=True, slots=True)
class TestRunPermission:
    """Proof that a test-sample run of one experiment was confirmed (and how)."""

    __test__ = False  # not a pytest test class

    lock: TestLock
    post_hoc: bool = False

    @property
    def experiment_id(self) -> str:
        """The experiment this permission is for."""
        return self.lock.experiment_id


class LockStore(Protocol):
    """Reads and writes the test lock of an experiment."""

    def read(self, experiment_id: str) -> TestLock | None:
        """The stored lock, or None if the experiment has none."""
        ...

    def write(self, lock: TestLock) -> str:
        """Store a new lock and return its location; never overwrite an existing one."""
        ...


class TestLockService:
    """Grants `TestRunPermission`s against the experiment's lock (ADR 0019)."""

    __test__ = False  # not a pytest test class

    def __init__(
        self,
        store: LockStore,
        probe: EnvironmentProbe,
        alert_sets: AlertSetSource,
        clock: Callable[[], datetime],
    ) -> None:
        """Wire the lock store, environment probe, alert sets and clock."""
        self._store = store
        self._probe = probe
        self._alert_sets = alert_sets
        self._clock = clock

    def authorize(
        self, experiment: Experiment, *, confirm_test: bool, post_hoc: bool = False
    ) -> TestRunPermission:
        """Create the lock on first use, or check the current environment against it.

        Raises:
            ConfigurationError: If the experiment is not a test-sample experiment or the
                test run was not confirmed.
            IntegrityError: If the environment or alert set differs from the lock and the
                run is not declared post hoc.
        """
        if experiment.alert_set is not AlertSet.TEST_SAMPLE:
            msg = f"experiment {experiment.name} runs on {experiment.alert_set}; no lock needed"
            raise ConfigurationError(msg)
        if not confirm_test:
            msg = "test-sample runs need an explicit confirmation (--confirm-test)"
            raise ConfigurationError(msg)
        current = self._current(experiment)
        existing = self._store.read(experiment.experiment_id)
        if existing is None:
            location = self._store.write(current)
            log.info("test_lock_created", experiment_id=experiment.experiment_id, at=location)
            return TestRunPermission(current, post_hoc=False)
        return _compare(existing, current, post_hoc=post_hoc)

    def _current(self, experiment: Experiment) -> TestLock:
        capture = self._probe.capture(experiment.models_used())
        return TestLock(
            experiment_id=experiment.experiment_id,
            git_sha=capture.git_sha,
            reproducibility_key=capture.reproducibility_key(),
            alert_set_hash=self._alert_sets.content_hash(AlertSet.TEST_SAMPLE),
            created_at=self._clock(),
        )


def _compare(existing: TestLock, current: TestLock, *, post_hoc: bool) -> TestRunPermission:
    changed = [
        name
        for name in ("reproducibility_key", "alert_set_hash")
        if getattr(existing, name) != getattr(current, name)
    ]
    if not changed:
        return TestRunPermission(existing, post_hoc=False)
    if not post_hoc:
        msg = (
            f"the environment differs from the test lock of {existing.experiment_id} "
            f"(changed: {', '.join(changed)}; locked at git {existing.git_sha}, now "
            f"{current.git_sha}); rerun with --post-hoc to run anyway, marked post hoc"
        )
        raise IntegrityError(msg)
    log.warning("test_run_post_hoc", experiment_id=existing.experiment_id, changed=changed)
    return TestRunPermission(existing, post_hoc=True)
