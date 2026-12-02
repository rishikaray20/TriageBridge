"""Ground-truth labels. Stored only in the ground-truth repository, never in the SIEM."""

from __future__ import annotations

from dataclasses import dataclass

from triagebench.domain.errors import InvariantViolationError
from triagebench.domain.scenario import validate_scenario_name


@dataclass(frozen=True, slots=True)
class GroundTruthLabel:
    """Whether one alert is related to an attack, according to one labelling method.

    `scenario_id` is not in the original field list of the plan; it is kept so labels can
    be summarised per scenario without loading alerts.
    """

    alert_id: str
    scenario_id: str
    is_attack: bool
    label_source: str
    labelling_method_version: str
    attack_step: str | None = None
    technique: str | None = None

    def __post_init__(self) -> None:
        """Validate ids and that benign labels carry no attack details."""
        for name in ("alert_id", "label_source", "labelling_method_version"):
            if not getattr(self, name).strip():
                msg = f"GroundTruthLabel.{name} must be non-empty"
                raise InvariantViolationError(msg)
        validate_scenario_name(self.scenario_id)
        if not self.is_attack and (self.attack_step or self.technique):
            msg = f"benign label for {self.alert_id} cannot name an attack step or technique"
            raise InvariantViolationError(msg)
