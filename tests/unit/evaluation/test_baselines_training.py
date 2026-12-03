from __future__ import annotations

from dataclasses import replace
from datetime import timedelta
from pathlib import Path

import pytest

from tests.builders import DB, T0, WEB, alert
from tests.fakes import InMemoryAlertSource, InMemoryGroundTruthRepository, InMemorySplitStore
from tests.fakes_baselines import InMemoryScenarioCatalog
from triagebench.adapters.classifier.lightgbm_store import LightGbmModelStore, LightGbmTrainer
from triagebench.application.baselines.features import ScenarioRange
from triagebench.application.splits import SplitChangedError, SplitGuard
from triagebench.domain.alert import Alert
from triagebench.domain.errors import ConfigurationError, IntegrityError, NotFoundError
from triagebench.domain.ground_truth import GroundTruthLabel
from triagebench.domain.splits import SplitManifest
from triagebench.evaluation.baselines import (
    BaselineTrainingRequest,
    BaselineTrainingService,
    BinaryCounts,
    LevelHistogram,
    TestSplitRefusedError,
    scenario_balanced_weights,
    tune_severity,
)
from triagebench.ports.reporting import SplitConfig

pytestmark = pytest.mark.unit

METHOD = "m-v1"
TRAIN = ("dev-a", "dev-b", "dev-c")
VALIDATION = "dev-v"
DEV = (*TRAIN, VALIDATION)
TEST = ("held",)
CONFIG = SplitConfig(DEV, TEST, VALIDATION, 2, 0.5, METHOD, 7)


def _scenario_alerts(name: str, attacks: int, benign: int) -> list[tuple[Alert, bool]]:
    rows: list[tuple[Alert, bool]] = []
    for index in range(attacks + benign):
        is_attack = index < attacks
        item = alert(
            f"{name}-{index:04d}",
            at=T0 + timedelta(minutes=3 * index),
            rule_id="31101" if is_attack else "9701",
            groups=("web", "attack") if is_attack else ("dovecot",),
            host=WEB if is_attack else DB,
            scenario_id=name,
        )
        level = (6 + index % 4) if is_attack else (3 if index % 7 else None)
        rows.append((replace(item, severity_level=level), is_attack))
    return rows


def _world(sizes: dict[str, tuple[int, int]]) -> tuple[list[Alert], InMemoryGroundTruthRepository]:
    alerts: list[Alert] = []
    repo = InMemoryGroundTruthRepository()
    for name, (attacks, benign) in sizes.items():
        for item, is_attack in _scenario_alerts(name, attacks, benign):
            alerts.append(item)
            repo.save_labels(
                [
                    GroundTruthLabel(
                        item.id, name, is_attack, "synthetic", METHOD, "scan" if is_attack else None
                    )
                ]
            )
    return alerts, repo


SIZES = {
    "dev-a": (90, 30),
    "dev-b": (20, 100),
    "dev-c": (60, 60),
    "dev-v": (25, 75),
    "held": (5, 5),
}


def _frozen_guard() -> SplitGuard:
    store = InMemorySplitStore(CONFIG)
    store.save_manifest(SplitManifest(DEV, TEST, VALIDATION, (), METHOD, 7))
    return SplitGuard(store)


def _service(
    tmp_path: Path,
    alerts: list[Alert],
    repo: InMemoryGroundTruthRepository,
    catalog: InMemoryScenarioCatalog | None = None,
) -> BaselineTrainingService:
    return BaselineTrainingService(
        catalog or InMemoryScenarioCatalog((*DEV, *TEST)),
        InMemoryAlertSource(alerts),
        repo,
        _frozen_guard(),
        LightGbmTrainer(num_boost_round=10, num_threads=1),
        LightGbmModelStore(tmp_path, now=lambda: T0),
    )


def _request() -> BaselineTrainingRequest:
    return BaselineTrainingRequest(TRAIN, VALIDATION, min_category_count=5, run_id="r")


def test_training_end_to_end(tmp_path: Path) -> None:
    alerts, repo = _world(SIZES)
    catalog = InMemoryScenarioCatalog((*DEV, *TEST))
    report = _service(tmp_path, alerts, repo, catalog).train(_request())
    assert "held" not in catalog.requested
    assert report.rows == 360
    assert [(c.scenario, c.attack, c.benign) for c in report.scenario_counts] == [
        ("dev-a", 90, 30),
        ("dev-b", 20, 100),
        ("dev-c", 60, 60),
    ]
    assert report.severity.k in range(4, 7)
    assert report.validation.gbdt.attack_recall == 1.0
    assert report.validation.gbdt.specificity == 1.0
    assert report.validation.severity.attack_recall == 1.0
    stored = LightGbmModelStore(tmp_path, now=lambda: T0).load()
    assert stored.info.model_hash == report.model_hash
    assert stored.info.metadata["severity_tuning"]["k"] == report.severity.k  # type: ignore[index]
    assert report.importances[0][1] >= report.importances[-1][1]
    text = "\n".join(report.lines())
    assert report.model_hash in text
    assert "severity k =" in text


def test_retraining_gives_the_same_hash(tmp_path: Path) -> None:
    alerts, repo = _world(SIZES)
    first = _service(tmp_path, alerts, repo).train(_request())
    second = _service(tmp_path, alerts, repo).train(_request())
    assert first.model_hash == second.model_hash


@pytest.mark.parametrize(
    ("train", "validation"),
    [(("dev-a", "held"), VALIDATION), (TRAIN, "held"), (("dev-a", "nowhere"), VALIDATION)],
)
def test_test_and_unassigned_scenarios_are_refused_before_reading(
    tmp_path: Path, train: tuple[str, ...], validation: str
) -> None:
    alerts, repo = _world(SIZES)
    catalog = InMemoryScenarioCatalog((*DEV, *TEST))
    service = _service(tmp_path, alerts, repo, catalog)
    with pytest.raises(TestSplitRefusedError):
        service.train(BaselineTrainingRequest(train, validation))
    assert catalog.requested == []


def test_changed_splits_are_refused(tmp_path: Path) -> None:
    alerts, repo = _world(SIZES)
    store = InMemorySplitStore(CONFIG)
    store.save_manifest(SplitManifest(DEV, TEST, VALIDATION, (), METHOD, 7))
    store.lock = "0" * 64
    service = BaselineTrainingService(
        InMemoryScenarioCatalog(DEV),
        InMemoryAlertSource(alerts),
        repo,
        SplitGuard(store),
        LightGbmTrainer(num_boost_round=5, num_threads=1),
        LightGbmModelStore(tmp_path, now=lambda: T0),
    )
    with pytest.raises(SplitChangedError):
        service.train(_request())


def test_missing_labels_are_integrity_errors(tmp_path: Path) -> None:
    alerts, repo = _world(SIZES)
    del repo.rows[(METHOD, "dev-a-0000")]
    with pytest.raises(IntegrityError, match="no m-v1 label"):
        _service(tmp_path, alerts, repo).train(_request())
    alerts, repo = _world(SIZES)
    extra = [a for a in alerts if a.id != "dev-b-0003"]
    with pytest.raises(IntegrityError, match="have no alert"):
        _service(tmp_path, extra, repo).train(_request())


def test_scenario_without_labels_is_not_found(tmp_path: Path) -> None:
    alerts, _ = _world(SIZES)
    with pytest.raises(NotFoundError):
        _service(tmp_path, alerts, InMemoryGroundTruthRepository()).train(_request())


@pytest.mark.parametrize(
    "kwargs",
    [
        {"train_scenarios": ()},
        {"train_scenarios": ("dev-a", "dev-a")},
        {"train_scenarios": ("dev-a",), "validation_scenario": "dev-a"},
        {"threshold": 1.5},
    ],
)
def test_request_validation(kwargs: dict[str, object]) -> None:
    with pytest.raises(ConfigurationError):
        BaselineTrainingRequest(**kwargs)  # type: ignore[arg-type]


def _histogram(cells: dict[int | None, tuple[int, int]]) -> LevelHistogram:
    histogram = LevelHistogram()
    for level, (benign, attack) in cells.items():
        for _ in range(benign):
            histogram.add(level, is_attack=False)
        for _ in range(attack):
            histogram.add(level, is_attack=True)
    return histogram


def test_severity_table_and_tie_break_to_lower_k() -> None:
    # Benign at level 3, attacks at level 10: every k in 4..10 separates perfectly.
    histograms = {
        "s1": _histogram({3: (8, 0), 10: (0, 2)}),
        "s2": _histogram({3: (5, 0), 10: (0, 5)}),
    }
    tuning = tune_severity(histograms)
    assert tuning.k == 4
    rows = {row.k: row for row in tuning.rows}
    assert rows[0].macro_balanced_accuracy == 0.5
    assert rows[0].macro_dismissal_rate == 0.0
    assert rows[4].macro_balanced_accuracy == 1.0
    assert rows[4].macro_attack_recall == 1.0
    assert rows[16].macro_attack_recall == 0.0
    assert rows[16].macro_dismissal_rate == 1.0
    assert tuning.to_dict()["k"] == 4


def test_missing_levels_always_escalate() -> None:
    counts = _histogram({None: (3, 1)}).counts_at(16)
    assert (counts.escalated_attacks, counts.escalated_benign) == (1, 3)
    assert counts.dismissal_rate == 0.0


def test_severity_tuning_needs_input() -> None:
    with pytest.raises(ConfigurationError):
        tune_severity({})
    with pytest.raises(ConfigurationError):
        tune_severity({"s": LevelHistogram()})


def test_binary_counts_rates() -> None:
    counts = BinaryCounts.from_pairs([(True, True), (True, False), (False, False), (False, True)])
    assert (counts.attack_recall, counts.specificity, counts.balanced_accuracy) == (0.5, 0.5, 0.5)
    assert counts.dismissal_rate == 0.5
    assert BinaryCounts().balanced_accuracy is None
    assert BinaryCounts().dismissal_rate is None
    only_benign = BinaryCounts.from_pairs([(False, False)])
    assert only_benign.attack_recall is None
    assert only_benign.balanced_accuracy == 1.0
    assert only_benign.to_dict()["alerts"] == 1


def test_weights_balance_scenarios_and_classes() -> None:
    targets = [1, 1, 1, 0, 1, 1]
    ranges = [ScenarioRange("a", 0, 4), ScenarioRange("b", 4, 6)]
    weights = scenario_balanced_weights(ranges, targets)
    assert sum(weights[0:3]) == pytest.approx(sum(weights[3:4]))
    assert sum(weights[0:4]) == pytest.approx(sum(weights[4:6]))
    assert sum(weights) / len(weights) == pytest.approx(1.0)
