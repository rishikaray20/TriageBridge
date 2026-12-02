from __future__ import annotations

import dataclasses
from datetime import timedelta

import pytest

from tests.builders import T0, label
from triagebench.domain.dataset import DatasetArtifact
from triagebench.domain.errors import InvariantViolationError
from triagebench.domain.ground_truth import GroundTruthLabel
from triagebench.domain.report import LabelledCount, ScenarioReport
from triagebench.domain.splits import SplitManifest, SplitName
from triagebench.domain.time import TimeWindow

pytestmark = pytest.mark.unit


def manifest(**overrides: object) -> SplitManifest:
    base = SplitManifest(
        dev_scenarios=("alpha", "beta"),
        test_scenarios=("gamma",),
        dev_sample_scenario="alpha",
        dev_sample_alert_ids=("a-2", "a-1"),
        label_method="m-v1",
        seed=7,
    )
    return dataclasses.replace(base, **overrides)  # type: ignore[arg-type]


class TestGroundTruthLabel:
    def test_benign_label_cannot_name_a_step(self) -> None:
        with pytest.raises(InvariantViolationError, match="benign"):
            GroundTruthLabel("a", "lab", False, "src", "m", attack_step="scan")

    def test_requires_identifiers(self) -> None:
        with pytest.raises(InvariantViolationError):
            dataclasses.replace(label("a", attack=True), alert_id="")

    def test_attack_label(self) -> None:
        assert label("a", attack=True, step="webshell").attack_step == "webshell"


class TestSplitManifest:
    def test_hash_is_order_independent_and_content_sensitive(self) -> None:
        reordered = manifest(dev_scenarios=("beta", "alpha"), dev_sample_alert_ids=("a-1", "a-2"))
        assert manifest().content_hash() == reordered.content_hash()
        assert manifest().content_hash() != manifest(seed=8).content_hash()
        assert len(manifest().content_hash()) == 64

    def test_splits_must_be_disjoint(self) -> None:
        with pytest.raises(InvariantViolationError, match="both"):
            manifest(test_scenarios=("alpha",))

    def test_test_split_cannot_be_empty(self) -> None:
        with pytest.raises(InvariantViolationError, match="hold out"):
            manifest(test_scenarios=())

    def test_dev_sample_comes_from_a_dev_scenario(self) -> None:
        with pytest.raises(InvariantViolationError, match="not a dev"):
            manifest(dev_sample_scenario="gamma")

    def test_dev_sample_ids_are_unique(self) -> None:
        with pytest.raises(InvariantViolationError, match="duplicate"):
            manifest(dev_sample_alert_ids=("a", "a"))

    def test_split_lookup(self) -> None:
        assert manifest().split_of("alpha") is SplitName.DEV
        assert manifest().split_of("gamma") is SplitName.TEST
        assert manifest().split_of("delta") is None


class TestScenarioReport:
    def report(self, **overrides: object) -> ScenarioReport:
        counts = (LabelledCount("r1", "rule", 2, 3),)
        base = ScenarioReport(
            scenario="lab",
            label_method="m",
            alerts=5,
            attack=2,
            benign=3,
            unlabelled=0,
            span=TimeWindow(T0, T0 + timedelta(hours=1)),
            by_source=counts,
            by_rule=counts,
            by_rule_group=counts,
        )
        return dataclasses.replace(base, **overrides)  # type: ignore[arg-type]

    def test_consistent_report(self) -> None:
        report = self.report()
        assert report.is_consistent
        assert report.attack_ratio == pytest.approx(0.4)

    def test_headline_must_add_up(self) -> None:
        with pytest.raises(InvariantViolationError, match="alerts"):
            self.report(alerts=6)

    def test_breakdowns_must_add_up(self) -> None:
        with pytest.raises(InvariantViolationError, match="per-rule"):
            self.report(by_rule=(LabelledCount("r1", "", 1, 3),))
        with pytest.raises(InvariantViolationError, match="per-source"):
            self.report(by_source=(LabelledCount("s", "", 1, 1),))

    def test_counts_must_be_non_negative(self) -> None:
        with pytest.raises(InvariantViolationError):
            LabelledCount("r", "", -1, 0)

    def test_empty_ratio(self) -> None:
        empty = self.report(
            alerts=0, attack=0, benign=0, by_rule=(), by_source=(), by_rule_group=()
        )
        assert empty.attack_ratio == 0.0


class TestDatasetArtifact:
    @pytest.mark.parametrize(
        ("change", "message"),
        [
            ({"url": "http://insecure"}, "https"),
            ({"size_bytes": 0}, "size"),
            ({"md5": "XYZ"}, "md5"),
            ({"name": ""}, "name"),
        ],
    )
    def test_validation(self, change: dict[str, object], message: str) -> None:
        artifact = DatasetArtifact("f.zip", "https://example.org/f.zip", 1, "0" * 32)
        with pytest.raises(InvariantViolationError, match=message):
            dataclasses.replace(artifact, **change)  # type: ignore[arg-type]
