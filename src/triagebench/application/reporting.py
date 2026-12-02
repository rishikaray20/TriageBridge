"""Use case: the data report (alert counts, label balance, rules, time span)."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import datetime, timedelta

from triagebench.domain.alert import Alert
from triagebench.domain.ground_truth import GroundTruthLabel
from triagebench.domain.report import DataReport, LabelledCount, ScenarioReport
from triagebench.domain.time import TimeWindow
from triagebench.ports.alerts import AlertSource
from triagebench.ports.datasets import ScenarioCatalog
from triagebench.ports.ground_truth import GroundTruthRepository
from triagebench.ports.reporting import DataReportWriter


class DataReportService:
    """Builds and writes the data report from loaded alerts and stored labels."""

    def __init__(
        self,
        catalog: ScenarioCatalog,
        alerts: AlertSource,
        labels: GroundTruthRepository,
        writer: DataReportWriter,
        methods: Sequence[str],
        now: Callable[[], datetime],
    ) -> None:
        """Wire collaborators; `methods[0]` is the primary labelling method."""
        self._catalog = catalog
        self._alerts = alerts
        self._labels = labels
        self._writer = writer
        self._methods = methods
        self._now = now

    def build(self, scenario_names: Sequence[str]) -> DataReport:
        """Compute per-scenario statistics for every labelling method."""
        primary: list[ScenarioReport] = []
        secondary: list[ScenarioReport] = []
        for name in scenario_names:
            alerts = [a.without_raw() for a in self._alerts.iter_alerts(self._catalog.get(name))]
            for index, method in enumerate(self._methods):
                labels = {label.alert_id: label for label in self._labels.iter_labels(method, name)}
                report = summarise_scenario(name, method, alerts, labels)
                (primary if index == 0 else secondary).append(report)
        return DataReport(self._now(), tuple(primary), tuple(secondary))

    def build_and_write(self, scenario_names: Sequence[str]) -> tuple[DataReport, str]:
        """Build the report and persist it; return the report and its location."""
        report = self.build(scenario_names)
        return report, self._writer.write(report)


def summarise_scenario(
    scenario: str,
    method: str,
    alerts: Sequence[Alert],
    labels: Mapping[str, GroundTruthLabel],
) -> ScenarioReport:
    """Count alerts by label, source system, rule and rule group for one scenario."""
    labelled = [(alert, labels[alert.id]) for alert in alerts if alert.id in labels]
    attack = sum(1 for _, label in labelled if label.is_attack)
    descriptions = {alert.rule_id: alert.rule_description for alert, _ in labelled}
    return ScenarioReport(
        scenario=scenario,
        label_method=method,
        alerts=len(alerts),
        attack=attack,
        benign=len(labelled) - attack,
        unlabelled=len(alerts) - len(labelled),
        span=_span(alert.timestamp for alert in alerts),
        by_source=_count(((a.source_system.value, lab.is_attack) for a, lab in labelled), {}),
        by_rule=_count(((a.rule_id, lab.is_attack) for a, lab in labelled), descriptions),
        by_rule_group=_count(
            ((group, lab.is_attack) for a, lab in labelled for group in a.rule_groups), {}
        ),
    )


def _count(
    pairs: Iterable[tuple[str, bool]], descriptions: Mapping[str, str]
) -> tuple[LabelledCount, ...]:
    counts: defaultdict[str, Counter[bool]] = defaultdict(Counter)
    for key, is_attack in pairs:
        counts[key][is_attack] += 1
    items = [
        LabelledCount(key, descriptions.get(key, ""), counter[True], counter[False])
        for key, counter in counts.items()
    ]
    return tuple(sorted(items, key=lambda item: (-item.total, item.key)))


def _span(timestamps: Iterable[datetime]) -> TimeWindow | None:
    values = list(timestamps)
    if not values:
        return None
    start, end = min(values), max(values)
    return TimeWindow(start, end + timedelta(seconds=1))
