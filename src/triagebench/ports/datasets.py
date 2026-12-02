"""Ports for dataset acquisition and the scenario catalogue."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from triagebench.domain.dataset import DatasetArtifact
from triagebench.domain.scenario import Scenario


@dataclass(frozen=True, slots=True)
class FetchReport:
    """What a download did for one artifact."""

    artifact: DatasetArtifact
    downloaded_bytes: int
    verified: bool
    skipped: bool


class DatasetProvider(Protocol):
    """Downloads, verifies and unpacks the artifacts of one scenario."""

    def artifacts_for(self, scenario_name: str) -> Sequence[DatasetArtifact]:
        """Return the artifacts the scenario needs (shared ones included)."""
        ...

    def missing_bytes(self, artifact: DatasetArtifact) -> int:
        """Bytes of `artifact` still to download (0 when complete and verified)."""
        ...

    def fetch(self, scenario_name: str) -> Sequence[FetchReport]:
        """Download with resume, verify checksums and unpack; idempotent."""
        ...


class ScenarioCatalog(Protocol):
    """Knows the configured scenarios and their hosts."""

    def names(self) -> tuple[str, ...]:
        """All configured scenario names, in configuration order."""
        ...

    def get(self, name: str) -> Scenario:
        """Return a scenario, with hosts when its inventory is available locally."""
        ...
