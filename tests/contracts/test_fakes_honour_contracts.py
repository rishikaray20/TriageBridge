"""The in-memory fakes used by application tests must behave like the real adapters."""

from __future__ import annotations

import pytest

from tests.contracts.ground_truth import GroundTruthRepositoryContract
from tests.contracts.system import CheckpointStoreContract
from tests.fakes import InMemoryCheckpointStore, InMemoryGroundTruthRepository
from triagebench.ports.ground_truth import GroundTruthRepository
from triagebench.ports.system import CheckpointStore

pytestmark = pytest.mark.unit


class TestInMemoryRepository(GroundTruthRepositoryContract):
    @pytest.fixture
    def repository(self) -> GroundTruthRepository:
        return InMemoryGroundTruthRepository()


class TestInMemoryCheckpoints(CheckpointStoreContract):
    @pytest.fixture
    def store(self) -> CheckpointStore:
        return InMemoryCheckpointStore()
