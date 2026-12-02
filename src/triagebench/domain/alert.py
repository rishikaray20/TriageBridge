"""The `Alert` entity: what an analyst (or agent) is asked to triage.

An alert never carries ground truth. Labels live only in the ground-truth repository
(ADR 0006); a unit test asserts that no field of `Alert` looks like a label.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime
from enum import StrEnum

from triagebench.domain.entities import Host
from triagebench.domain.errors import InvariantViolationError
from triagebench.domain.frozen import freeze_mapping
from triagebench.domain.provenance import Provenance
from triagebench.domain.scenario import validate_scenario_name
from triagebench.domain.time import ensure_utc

MAX_SEVERITY_LEVEL = 15


class SourceSystem(StrEnum):
    """The detector that raised an alert."""

    WAZUH = "wazuh"
    SURICATA = "suricata"
    AMINER = "aminer"


@dataclass(frozen=True, slots=True)
class Alert:
    """A single detector alert, normalised, with its raw payload kept read-only."""

    id: str
    timestamp: datetime
    rule_id: str
    rule_description: str
    rule_groups: tuple[str, ...]
    severity_level: int | None
    host: Host
    scenario_id: str
    source_system: SourceSystem
    provenance: Provenance
    # Accepts any JSON object; __post_init__ stores a deep-frozen copy (values are FrozenJson).
    raw: Mapping[str, object] = field(default_factory=dict, compare=False, hash=False)

    def __post_init__(self) -> None:
        """Enforce invariants and freeze the raw payload."""
        if not self.id.strip():
            raise InvariantViolationError("Alert.id must be non-empty")
        if not self.rule_id.strip():
            raise InvariantViolationError("Alert.rule_id must be non-empty")
        if not self.rule_description.strip():
            raise InvariantViolationError("Alert.rule_description must be non-empty")
        object.__setattr__(self, "timestamp", ensure_utc(self.timestamp, field="Alert.timestamp"))
        validate_scenario_name(self.scenario_id)
        level = self.severity_level
        if level is not None and not 0 <= level <= MAX_SEVERITY_LEVEL:
            msg = f"Alert.severity_level must be in 0..{MAX_SEVERITY_LEVEL}, got {level}"
            raise InvariantViolationError(msg)
        object.__setattr__(self, "rule_groups", tuple(self.rule_groups))
        object.__setattr__(self, "raw", freeze_mapping(self.raw))

    def without_raw(self) -> Alert:
        """Return an equal alert without the raw payload (several kB less per alert).

        Use it when many alerts must be held in memory and only normalised fields are needed.
        """
        return replace(self, raw={})
