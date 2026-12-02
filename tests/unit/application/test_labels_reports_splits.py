from __future__ import annotations

import dataclasses
from collections.abc import Sequence
from datetime import UTC, datetime

import pytest

from tests.builders import alert, label, scenario
from tests.fakes import (
    FixedLabelProvider,
    InMemoryAlertSource,
    InMemoryGroundTruthRepository,
    InMemorySplitStore,
    RecordingReportWriter,
)
from triagebench.application.labels import GroundTruthBuildService
from triagebench.application.reporting import DataReportService, summarise_scenario
from triagebench.application.splits import (
    SplitChangedError,
    SplitFreezeService,
    SplitGuard,
    stratified_sample,
)
from triagebench.domain.alert import Alert, SourceSystem
from triagebench.domain.errors import IntegrityError
from triagebench.domain.scenario import Scenario
from triagebench.ports.reporting import SplitConfig

pytestmark = pytest.mark.unit

NOW = datetime(2031, 1, 1, tzinfo=UTC)


def many_alerts(count: int = 40) -> list[Alert]:
    return [alert(f"a-{i:03d}", rule_id=f"r{i % 4}", line=i + 1) for i in range(count)]


class Catalog:
    def __init__(self, *scenarios: Scenario) -> None:
        self._by_name = {s.name: s for s in scenarios}

    def names(self) -> tuple[str, ...]:
        return tuple(self._by_name)

    def get(self, name: str) -> Scenario:
        return self._by_name[name]


class TestGroundTruthBuild:
    def test_builds_one_label_per_alert_per_method(self) -> None:
        repo = InMemoryGroundTruthRepository()
        source = InMemoryAlertSource([alert("a-1"), alert("a-2")])
        providers = [FixedLabelProvider("m-v1", {"a-1"}), FixedLabelProvider("t-v1", set())]
        reports = GroundTruthBuildService([source], providers, repo).build(scenario())
        assert [(r.method_version, r.attack, r.benign) for r in reports] == [
            ("m-v1", 1, 1),
            ("t-v1", 0, 2),
        ]
        assert len(repo.rows) == 4

    def test_rebuild_replaces_old_labels(self) -> None:
        repo = InMemoryGroundTruthRepository()
        repo.save_labels([label("stale", attack=True)])
        source = InMemoryAlertSource([alert("a-1")])
        GroundTruthBuildService([source], [FixedLabelProvider("m-v1", set())], repo).build(
            scenario()
        )
        assert repo.get_label("m-v1", "stale") is None

    def test_missing_labels_are_an_integrity_error(self) -> None:
        source = InMemoryAlertSource([alert("a-1"), alert("a-2")])
        service = GroundTruthBuildService(
            [source], [FixedLabelProvider("m-v1", set(), drop=1)], InMemoryGroundTruthRepository()
        )
        with pytest.raises(IntegrityError, match="1 missing"):
            service.build(scenario())

    def test_duplicate_alert_ids_are_an_integrity_error(self) -> None:
        source = InMemoryAlertSource([alert("a-1"), alert("a-1", line=2)])
        service = GroundTruthBuildService(
            [source], [FixedLabelProvider("m-v1", set())], InMemoryGroundTruthRepository()
        )
        with pytest.raises(IntegrityError, match="not unique"):
            service.build(scenario())

    def test_wrong_method_is_an_integrity_error(self) -> None:
        class Liar(FixedLabelProvider):
            @property
            def method_version(self) -> str:
                return "claimed"

        service = GroundTruthBuildService(
            [InMemoryAlertSource([alert()])],
            [Liar("actual", set())],
            InMemoryGroundTruthRepository(),
        )
        with pytest.raises(IntegrityError, match="another method"):
            service.build(scenario())


class TestDataReport:
    def test_summary_adds_up(self) -> None:
        alerts = [alert("a-1"), alert("a-2", rule_id="9"), alert("a-3", source=SourceSystem.AMINER)]
        labels = {"a-1": label("a-1", attack=True), "a-2": label("a-2", attack=False)}
        report = summarise_scenario("lab", "m-v1", alerts, labels)
        assert (report.alerts, report.attack, report.benign, report.unlabelled) == (3, 1, 1, 1)
        assert not report.is_consistent
        assert report.by_rule[0].description.startswith("sshd")
        assert report.span is not None

    def test_empty_scenario(self) -> None:
        report = summarise_scenario("lab", "m-v1", [], {})
        assert report.span is None
        assert report.alerts == 0

    def test_primary_and_secondary_methods(self) -> None:
        repo = InMemoryGroundTruthRepository()
        repo.save_labels(
            [label("a-1", attack=True, method="p"), label("a-1", attack=False, method="s")]
        )
        writer = RecordingReportWriter()
        service = DataReportService(
            Catalog(scenario()),
            InMemoryAlertSource([alert()]),
            repo,
            writer,
            ["p", "s"],
            lambda: NOW,
        )
        report, where = service.build_and_write(["lab"])
        assert where == "memory://report"
        assert [r.attack for r in report.scenarios] == [1]
        assert [r.benign for r in report.secondary] == [1]
        assert report.generated_at == NOW


CONFIG = SplitConfig(
    dev_scenarios=("lab", "dev2"),
    test_scenarios=("held",),
    dev_sample_scenario="lab",
    dev_sample_size=10,
    dev_sample_attack_fraction=0.5,
    label_method="m-v1",
    seed=11,
)


def labelled_repo(alerts: Sequence[Alert], attack_every: int = 2) -> InMemoryGroundTruthRepository:
    repo = InMemoryGroundTruthRepository()
    repo.save_labels(label(a.id, attack=i % attack_every == 0) for i, a in enumerate(alerts))
    return repo


class TestStratifiedSample:
    def test_balanced_reproducible_and_rule_diverse(self) -> None:
        alerts = many_alerts()
        labels = {lab.alert_id: lab for lab in labelled_repo(alerts).iter_labels("m-v1", "lab")}
        first = stratified_sample(alerts, labels, 10, 0.5, seed=3)
        assert first == stratified_sample(alerts, labels, 10, 0.5, seed=3)
        assert first != stratified_sample(alerts, labels, 10, 0.5, seed=4)
        assert sum(labels[i].is_attack for i in first) == 5
        rules = {a.rule_id for a in alerts if a.id in first}
        assert len(rules) >= 2

    def test_too_few_alerts_in_a_stratum(self) -> None:
        alerts = many_alerts(4)
        labels = {a.id: label(a.id, attack=False) for a in alerts}
        with pytest.raises(IntegrityError, match="attack"):
            stratified_sample(alerts, labels, 4, 0.5, seed=1)


class TestSplits:
    def frozen_store(self) -> InMemorySplitStore:
        alerts = many_alerts()
        store = InMemorySplitStore(CONFIG)
        SplitFreezeService(
            store, Catalog(scenario()), InMemoryAlertSource(alerts), labelled_repo(alerts)
        ).freeze()
        return store

    def test_freeze_writes_manifest_and_lock(self) -> None:
        store = self.frozen_store()
        assert store.manifest is not None
        assert len(store.manifest.dev_sample_alert_ids) == 10
        assert store.lock == store.manifest.content_hash()
        assert SplitGuard(store).verify() == store.manifest

    def test_guard_requires_frozen_splits(self) -> None:
        with pytest.raises(SplitChangedError, match="not frozen"):
            SplitGuard(InMemorySplitStore(CONFIG)).verify()

    def test_guard_detects_tampered_manifest(self) -> None:
        store = self.frozen_store()
        assert store.manifest is not None
        store.manifest = dataclasses.replace(store.manifest, seed=99)
        with pytest.raises(SplitChangedError, match="hash"):
            SplitGuard(store).verify()
        assert SplitGuard(store).verify(allow_change=True).seed == 99

    @pytest.mark.parametrize(
        ("change", "message"),
        [
            ({"dev_scenarios": ("lab",)}, "dev scenarios"),
            ({"test_scenarios": ("held", "more")}, "test scenarios"),
            ({"seed": 12}, "seed"),
        ],
    )
    def test_guard_detects_config_drift(self, change: dict[str, object], message: str) -> None:
        store = self.frozen_store()
        store.config = dataclasses.replace(CONFIG, **change)  # type: ignore[arg-type]
        with pytest.raises(SplitChangedError, match=message):
            SplitGuard(store).verify()
