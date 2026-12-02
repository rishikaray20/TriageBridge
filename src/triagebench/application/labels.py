"""Use case: build ground-truth labels for a scenario (data-building path only)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from triagebench.domain.alert import Alert
from triagebench.domain.errors import IntegrityError
from triagebench.domain.ground_truth import GroundTruthLabel
from triagebench.domain.scenario import Scenario
from triagebench.ports.alerts import AlertSource
from triagebench.ports.ground_truth import GroundTruthRepository, LabelProvider


@dataclass(frozen=True, slots=True)
class LabelBuildReport:
    """Counts for one labelling method on one scenario."""

    scenario: str
    method_version: str
    alerts: int
    attack: int
    benign: int


class GroundTruthBuildService:
    """Derives labels with every configured method and stores them, one per alert."""

    def __init__(
        self,
        alert_sources: Sequence[AlertSource],
        providers: Sequence[LabelProvider],
        repository: GroundTruthRepository,
    ) -> None:
        """Wire the alert sources, label providers and the label repository."""
        self._alert_sources = alert_sources
        self._providers = providers
        self._repository = repository

    def build(self, scenario: Scenario) -> list[LabelBuildReport]:
        """Rebuild every method's labels for `scenario`.

        Raises:
            IntegrityError: If a provider does not return exactly one label per alert.
        """
        alerts = [
            alert.without_raw()
            for source in self._alert_sources
            for alert in source.iter_alerts(scenario)
        ]
        return [self._build_one(scenario, provider, alerts) for provider in self._providers]

    def _build_one(
        self, scenario: Scenario, provider: LabelProvider, alerts: Sequence[Alert]
    ) -> LabelBuildReport:
        labels = list(provider.labels_for(scenario, alerts))
        _check_one_label_per_alert(provider.method_version, alerts, labels)
        self._repository.delete_labels(provider.method_version, scenario.name)
        self._repository.save_labels(labels)
        attack = sum(1 for label in labels if label.is_attack)
        return LabelBuildReport(
            scenario=scenario.name,
            method_version=provider.method_version,
            alerts=len(alerts),
            attack=attack,
            benign=len(labels) - attack,
        )


def _check_one_label_per_alert(
    method: str, alerts: Sequence[Alert], labels: Sequence[GroundTruthLabel]
) -> None:
    alert_ids = [alert.id for alert in alerts]
    label_ids = [label.alert_id for label in labels]
    if len(set(alert_ids)) != len(alert_ids):
        msg = f"{method}: alert ids are not unique"
        raise IntegrityError(msg)
    if sorted(alert_ids) != sorted(label_ids):
        missing = len(set(alert_ids) - set(label_ids))
        extra = len(set(label_ids) - set(alert_ids))
        msg = f"{method}: labels do not match alerts one-to-one ({missing} missing, {extra} extra)"
        raise IntegrityError(msg)
    wrong_method = [label for label in labels if label.labelling_method_version != method]
    if wrong_method:
        msg = f"{method}: provider returned labels of another method"
        raise IntegrityError(msg)
