"""Test-lock files at `<results_dir>/<experiment_id>/test.lock` (JSON, ADR 0019)."""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

from triagebench.application.experiments.lock import TestLock
from triagebench.domain.errors import (
    ConfigurationError,
    ExternalServiceError,
    IntegrityError,
    InvariantViolationError,
)

LOCK_FILE = "test.lock"
_EXPERIMENT_ID = re.compile(r"[0-9a-f]{16}")


class JsonLockStore:
    """`LockStore` keeping one JSON lock file per experiment directory."""

    def __init__(self, results_dir: Path) -> None:
        """Keep locks under `results_dir` (created on first write)."""
        self._results_dir = results_dir

    def path_for(self, experiment_id: str) -> Path:
        """The lock file of `experiment_id`.

        Raises:
            ConfigurationError: If the id is not 16 lower-case hex characters.
        """
        if _EXPERIMENT_ID.fullmatch(experiment_id) is None:
            msg = f"experiment id {experiment_id!r} is not 16 hex characters"
            raise ConfigurationError(msg)
        return self._results_dir / experiment_id / LOCK_FILE

    def read(self, experiment_id: str) -> TestLock | None:
        """The stored lock, or None.

        Raises:
            IntegrityError: If the file exists but is not a valid lock.
            ExternalServiceError: If it cannot be read.
        """
        path = self.path_for(experiment_id)
        try:
            text = path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return None
        except OSError as error:
            msg = f"cannot read test lock {path}: {error}"
            raise ExternalServiceError(msg) from error
        try:
            body = json.loads(text)
            lock = TestLock(
                experiment_id=str(body["experiment_id"]),
                git_sha=str(body["git_sha"]),
                reproducibility_key=str(body["reproducibility_key"]),
                alert_set_hash=str(body["alert_set_hash"]),
                created_at=datetime.fromisoformat(str(body["created_at"])),
            )
        except (ValueError, KeyError, TypeError, InvariantViolationError) as error:
            msg = f"test lock {path} is not valid: {error}"
            raise IntegrityError(msg) from error
        if lock.experiment_id != experiment_id:
            msg = f"test lock {path} belongs to experiment {lock.experiment_id}"
            raise IntegrityError(msg)
        return lock

    def write(self, lock: TestLock) -> str:
        """Create the lock file; refuse to overwrite one.

        Raises:
            IntegrityError: If a lock already exists.
            ExternalServiceError: If it cannot be written.
        """
        path = self.path_for(lock.experiment_id)
        text = json.dumps(lock.to_dict(), indent=2, sort_keys=True) + "\n"
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            msg = f"cannot create {path.parent}: {error}"
            raise ExternalServiceError(msg) from error
        try:
            with path.open("x", encoding="utf-8", newline="\n") as handle:
                handle.write(text)
        except FileExistsError as error:
            msg = f"test lock {path} already exists; locks are never overwritten"
            raise IntegrityError(msg) from error
        except OSError as error:
            msg = f"cannot write test lock {path}: {error}"
            raise ExternalServiceError(msg) from error
        return str(path)
