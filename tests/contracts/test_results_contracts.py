"""The DuckDB results store and the in-memory fake honour the same contract."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.contracts.results import ResultsStoreContract
from tests.fakes_experiments import InMemoryResultsStore
from triagebench.adapters.results.duckdb_store import DuckDbResultsStore
from triagebench.ports.experiments import ResultsStore

pytestmark = pytest.mark.unit


class TestDuckDbResultsStore(ResultsStoreContract):
    @pytest.fixture
    def store(self, tmp_path: Path) -> Iterator[ResultsStore]:
        with DuckDbResultsStore(tmp_path / "results" / "results.duckdb") as store:
            yield store


class TestInMemoryResultsStore(ResultsStoreContract):
    @pytest.fixture
    def store(self) -> ResultsStore:
        return InMemoryResultsStore()
