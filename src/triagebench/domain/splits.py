"""Frozen evaluation splits (ADR 0007)."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from enum import StrEnum

from triagebench.domain.errors import InvariantViolationError
from triagebench.domain.scenario import validate_scenario_name


class SplitName(StrEnum):
    """Evaluation splits. Scenarios, never single alerts, are assigned to a split."""

    DEV = "dev"
    TEST = "test"


@dataclass(frozen=True, slots=True)
class SplitManifest:
    """The frozen assignment of scenarios to splits plus the dev sample of alert ids."""

    dev_scenarios: tuple[str, ...]
    test_scenarios: tuple[str, ...]
    dev_sample_scenario: str
    dev_sample_alert_ids: tuple[str, ...]
    label_method: str
    seed: int

    def __post_init__(self) -> None:
        """Check scenario names, disjointness and the dev sample's origin."""
        for name in (*self.dev_scenarios, *self.test_scenarios, self.dev_sample_scenario):
            validate_scenario_name(name)
        overlap = set(self.dev_scenarios) & set(self.test_scenarios)
        if overlap:
            msg = f"scenarios in both dev and test: {sorted(overlap)}"
            raise InvariantViolationError(msg)
        if not self.test_scenarios:
            raise InvariantViolationError("the test split must hold out at least one scenario")
        if self.dev_sample_scenario not in self.dev_scenarios:
            msg = f"dev sample scenario {self.dev_sample_scenario} is not a dev scenario"
            raise InvariantViolationError(msg)
        if len(set(self.dev_sample_alert_ids)) != len(self.dev_sample_alert_ids):
            raise InvariantViolationError("dev sample contains duplicate alert ids")

    def split_of(self, scenario: str) -> SplitName | None:
        """Return the split a scenario belongs to, or None if unassigned."""
        if scenario in self.dev_scenarios:
            return SplitName.DEV
        if scenario in self.test_scenarios:
            return SplitName.TEST
        return None

    def to_canonical_dict(self) -> dict[str, object]:
        """Return a plain, order-stable representation used for hashing and storage."""
        return {
            "dev_scenarios": sorted(self.dev_scenarios),
            "test_scenarios": sorted(self.test_scenarios),
            "dev_sample": {
                "scenario": self.dev_sample_scenario,
                "alert_ids": sorted(self.dev_sample_alert_ids),
            },
            "label_method": self.label_method,
            "seed": self.seed,
        }

    def content_hash(self) -> str:
        """SHA-256 of the canonical JSON form; identical content gives an identical hash."""
        canonical = json.dumps(self.to_canonical_dict(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
