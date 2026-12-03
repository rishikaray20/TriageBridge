"""The JSONL ledger and the in-memory fake honour the same ledger contract."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.contracts.ledger import LedgerContract
from tests.fakes_ledger import InMemoryLedgerStore
from triagebench.adapters.ledger.jsonl import JsonlLedgerFactory, JsonlLedgerReader
from triagebench.ports.ledger import LedgerFactory, LedgerReader

pytestmark = pytest.mark.unit


class TestJsonlLedger(LedgerContract):
    @pytest.fixture
    def factory(self, tmp_path: Path) -> LedgerFactory:
        return JsonlLedgerFactory(tmp_path / "runs")

    @pytest.fixture
    def reader(self) -> LedgerReader:
        return JsonlLedgerReader()


class TestInMemoryLedger(LedgerContract):
    @pytest.fixture
    def store(self) -> InMemoryLedgerStore:
        return InMemoryLedgerStore()

    @pytest.fixture
    def factory(self, store: InMemoryLedgerStore) -> LedgerFactory:
        return store

    @pytest.fixture
    def reader(self, store: InMemoryLedgerStore) -> LedgerReader:
        return store
