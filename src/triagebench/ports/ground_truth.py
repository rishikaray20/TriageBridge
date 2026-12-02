"""Ports for producing and storing ground-truth labels (data-building path only)."""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Sequence
from typing import Protocol

from triagebench.domain.alert import Alert
from triagebench.domain.ground_truth import GroundTruthLabel
from triagebench.domain.scenario import Scenario


class LabelProvider(Protocol):
    """Derives one label per alert for a single labelling method."""

    @property
    def method_version(self) -> str:
        """Identifier of the labelling method, e.g. `ait-event-v1`."""
        ...

    def labels_for(self, scenario: Scenario, alerts: Sequence[Alert]) -> Iterator[GroundTruthLabel]:
        """Yield exactly one label per alert, or raise `IntegrityError`."""
        ...


class GroundTruthRepository(Protocol):
    """Stores labels outside the SIEM, keyed by (method, alert id)."""

    def save_labels(self, labels: Iterable[GroundTruthLabel]) -> int:
        """Insert or replace labels; return how many were stored."""
        ...

    def get_label(self, method_version: str, alert_id: str) -> GroundTruthLabel | None:
        """Return one label, or None if absent."""
        ...

    def iter_labels(self, method_version: str, scenario_id: str) -> Iterator[GroundTruthLabel]:
        """Yield all labels of one method and scenario, ordered by alert id."""
        ...

    def delete_labels(self, method_version: str, scenario_id: str) -> int:
        """Remove labels of one method and scenario; return how many were removed."""
        ...
