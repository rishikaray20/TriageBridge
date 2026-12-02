"""Ports for persisting generated reports and split manifests."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from triagebench.domain.report import DataReport
from triagebench.domain.splits import SplitManifest


@dataclass(frozen=True, slots=True)
class SplitConfig:
    """The human-edited split configuration (`config/splits.yaml`)."""

    dev_scenarios: tuple[str, ...]
    test_scenarios: tuple[str, ...]
    dev_sample_scenario: str
    dev_sample_size: int
    dev_sample_attack_fraction: float
    label_method: str
    seed: int


class DataReportWriter(Protocol):
    """Renders and stores the data report."""

    def write(self, report: DataReport) -> str:
        """Persist `report` and return where it was written."""
        ...


class SplitStore(Protocol):
    """Loads the split configuration and stores the frozen manifest and its lock."""

    def load_config(self) -> SplitConfig:
        """Read the split configuration."""
        ...

    def save_manifest(self, manifest: SplitManifest) -> None:
        """Write the manifest and record its content hash (the lock)."""
        ...

    def load_manifest(self) -> SplitManifest | None:
        """Read the stored manifest, or None if splits were never frozen."""
        ...

    def load_locked_hash(self) -> str | None:
        """Read the hash recorded at freeze time, or None."""
        ...
