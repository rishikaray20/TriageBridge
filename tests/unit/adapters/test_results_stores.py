"""DuckDB results store (persistence, error mapping) and the JSON test-lock files."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.builders import T0
from tests.contracts.results import decision_record
from tests.fakes_experiments import CAPTURE
from triagebench.adapters.results.duckdb_store import DuckDbResultsStore
from triagebench.adapters.results.lock_file import JsonLockStore
from triagebench.application.experiments.lock import TestLock
from triagebench.domain.errors import ConfigurationError, ExternalServiceError, IntegrityError

pytestmark = pytest.mark.unit

EXPERIMENT = "0123456789abcdef"


def test_duckdb_store_persists_across_connections(tmp_path: Path) -> None:
    path = tmp_path / "results.duckdb"
    with DuckDbResultsStore(path) as store:
        store.append(decision_record("a-1"))
        store.save_environment(EXPERIMENT, "inv-1", CAPTURE)
    with DuckDbResultsStore(path) as store:
        store.append(decision_record("a-2"))
        assert [r.alert_id for r in store.records(EXPERIMENT)] == ["a-1", "a-2"]
        assert store.environments(EXPERIMENT) == (CAPTURE,)
        assert store.records(EXPERIMENT)[0].completed_at.tzinfo is not None


def test_duckdb_errors_become_domain_errors(tmp_path: Path) -> None:
    blocker = tmp_path / "file"
    blocker.write_text("x", encoding="utf-8")
    with pytest.raises(ExternalServiceError, match="cannot open"):
        DuckDbResultsStore(blocker / "results.duckdb")
    not_a_db = tmp_path / "junk.duckdb"
    not_a_db.write_bytes(b"this is not a duckdb file" * 100)
    with pytest.raises(ExternalServiceError):
        DuckDbResultsStore(not_a_db)
    store = DuckDbResultsStore(tmp_path / "ok.duckdb")
    store.close()
    store.close()
    with pytest.raises(ExternalServiceError, match="failed"):
        store.records(EXPERIMENT)
    with pytest.raises(ExternalServiceError, match="failed"):
        store.append(decision_record())


def _lock(experiment_id: str = EXPERIMENT) -> TestLock:
    return TestLock(experiment_id, "a" * 40, "k" * 64, "h" * 64, T0)


def test_lock_file_round_trip_and_never_overwrites(tmp_path: Path) -> None:
    store = JsonLockStore(tmp_path / "results")
    assert store.read(EXPERIMENT) is None
    location = store.write(_lock())
    assert Path(location) == tmp_path / "results" / EXPERIMENT / "test.lock"
    assert json.loads(Path(location).read_text(encoding="utf-8"))["git_sha"] == "a" * 40
    assert store.read(EXPERIMENT) == _lock()
    with pytest.raises(IntegrityError, match="never overwritten"):
        store.write(_lock())


def test_lock_file_rejects_bad_ids_and_bad_content(tmp_path: Path) -> None:
    store = JsonLockStore(tmp_path)
    with pytest.raises(ConfigurationError):
        store.path_for("../escape")
    path = store.path_for(EXPERIMENT)
    path.parent.mkdir(parents=True)
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(IntegrityError, match="not valid"):
        store.read(EXPERIMENT)
    other = _lock("fedcba9876543210").to_dict()
    path.write_text(json.dumps(other), encoding="utf-8")
    with pytest.raises(IntegrityError, match="belongs to"):
        store.read(EXPERIMENT)


def test_lock_file_io_errors(tmp_path: Path) -> None:
    blocker = tmp_path / "results"
    blocker.write_text("a file where the directory should be", encoding="utf-8")
    store = JsonLockStore(blocker)
    with pytest.raises(ExternalServiceError):
        store.write(_lock())
    directory_store = JsonLockStore(tmp_path / "other")
    directory_store.path_for(EXPERIMENT).mkdir(parents=True)  # a directory, not a file
    with pytest.raises(ExternalServiceError):
        directory_store.read(EXPERIMENT)
