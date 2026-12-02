"""The data report: alert and label statistics per scenario."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from triagebench.domain.errors import InvariantViolationError
from triagebench.domain.time import TimeWindow


@dataclass(frozen=True, slots=True)
class LabelledCount:
    """Alert counts for one key (a rule, rule group or source), split by label."""

    key: str
    description: str
    attack: int
    benign: int

    def __post_init__(self) -> None:
        """Counts are non-negative."""
        if self.attack < 0 or self.benign < 0:
            msg = f"counts for {self.key} must be non-negative"
            raise InvariantViolationError(msg)

    @property
    def total(self) -> int:
        """Attack plus benign."""
        return self.attack + self.benign


@dataclass(frozen=True, slots=True)
class ScenarioReport:
    """Statistics for one scenario under one labelling method."""

    scenario: str
    label_method: str
    alerts: int
    attack: int
    benign: int
    unlabelled: int
    span: TimeWindow | None
    by_source: tuple[LabelledCount, ...]
    by_rule: tuple[LabelledCount, ...]
    by_rule_group: tuple[LabelledCount, ...]

    def __post_init__(self) -> None:
        """The headline numbers must add up."""
        if self.alerts != self.attack + self.benign + self.unlabelled:
            msg = (
                f"{self.scenario}: alerts ({self.alerts}) != attack ({self.attack}) + "
                f"benign ({self.benign}) + unlabelled ({self.unlabelled})"
            )
            raise InvariantViolationError(msg)
        if sum(item.total for item in self.by_rule) != self.attack + self.benign:
            raise InvariantViolationError(f"{self.scenario}: per-rule counts do not add up")
        if sum(item.total for item in self.by_source) != self.attack + self.benign:
            raise InvariantViolationError(f"{self.scenario}: per-source counts do not add up")

    @property
    def attack_ratio(self) -> float:
        """Share of labelled alerts that are attacks (0.0 if nothing is labelled)."""
        labelled = self.attack + self.benign
        return self.attack / labelled if labelled else 0.0

    @property
    def is_consistent(self) -> bool:
        """True when every alert has exactly one label."""
        return self.unlabelled == 0


@dataclass(frozen=True, slots=True)
class DataReport:
    """The full data report across scenarios."""

    generated_at: datetime
    scenarios: tuple[ScenarioReport, ...]
    secondary: tuple[ScenarioReport, ...] = ()
