from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from tests.builders import alert, event, label
from tests.contracts.ground_truth import GroundTruthRepositoryContract
from tests.contracts.system import CheckpointStoreContract
from triagebench.adapters.ground_truth.sqlite_repository import SqliteGroundTruthRepository
from triagebench.adapters.opensearch.documents import (
    alert_to_document,
    document_to_alert,
    document_to_event,
    event_to_document,
    flatten,
    nest,
)
from triagebench.adapters.opensearch.mappings import (
    IndexNames,
    alerts_template,
    telemetry_flat_fields,
    telemetry_template,
)
from triagebench.adapters.storage.checkpoints import JsonCheckpointStore
from triagebench.adapters.storage.markdown_report import MarkdownDataReportWriter, render
from triagebench.adapters.storage.splits import FileSplitStore
from triagebench.application.reporting import summarise_scenario
from triagebench.domain.errors import ConfigurationError
from triagebench.domain.report import DataReport
from triagebench.domain.splits import SplitManifest
from triagebench.ports.ground_truth import GroundTruthRepository
from triagebench.ports.system import CheckpointStore

pytestmark = pytest.mark.unit


class TestDocuments:
    def test_nest_and_flatten_are_inverse(self) -> None:
        flat = {"a.b": 1, "a.c": [1, 2], "d": "x"}
        assert nest(flat) == {"a": {"b": 1, "c": [1, 2]}, "d": "x"}
        assert flatten(nest(flat)) == flat

    def test_event_round_trip(self) -> None:
        original = event(fields={"source.ip": "10.9.9.9", "source.port": 22})
        document = event_to_document(original)
        assert document["source"] == {"ip": "10.9.9.9", "port": 22}
        restored = document_to_event(json.loads(json.dumps(document)))
        assert restored == original
        assert restored.fields == original.fields

    def test_alert_round_trip_keeps_raw(self) -> None:
        original = alert()
        document = json.loads(json.dumps(alert_to_document(original)))
        assert document["rule"]["level"] == 5
        restored = document_to_alert(document)
        assert restored == original
        assert restored.raw["rule"]["id"] == "5710"  # type: ignore[index]


class TestMappings:
    def test_index_names(self) -> None:
        names = IndexNames("test-")
        assert names.telemetry("lab") == "test-telemetry-lab"
        assert names.alerts_pattern == "test-alerts-*"

    def test_templates_are_strict(self) -> None:
        telemetry = telemetry_template("telemetry-*")["template"]["mappings"]
        alerts = alerts_template("alerts-*")["template"]["mappings"]
        assert telemetry["dynamic"] == alerts["dynamic"] == "strict"
        assert alerts["properties"]["raw"] == {"type": "object", "enabled": False}
        assert telemetry["properties"]["source"]["properties"]["ip"] == {"type": "ip"}

    def test_every_document_field_is_mapped(self) -> None:
        mapped = set(telemetry_flat_fields())
        document_fields = set(flatten(event_to_document(event())))
        assert document_fields <= mapped


class TestSqliteRepository(GroundTruthRepositoryContract):
    @pytest.fixture
    def repository(self, tmp_path: Path) -> GroundTruthRepository:
        return SqliteGroundTruthRepository(tmp_path / "gt" / "labels.sqlite")

    def test_persists_across_instances(self, tmp_path: Path) -> None:
        path = tmp_path / "labels.sqlite"
        SqliteGroundTruthRepository(path).save_labels([label("a-1", attack=True, step="exfil")])
        reopened = SqliteGroundTruthRepository(path).get_label("m-v1", "a-1")
        assert reopened is not None
        assert reopened.attack_step == "exfil"


class TestJsonCheckpoints(CheckpointStoreContract):
    @pytest.fixture
    def store(self, tmp_path: Path) -> CheckpointStore:
        return JsonCheckpointStore(tmp_path / "state")

    def test_unsafe_namespace_is_sanitised(self, tmp_path: Path) -> None:
        JsonCheckpointStore(tmp_path).mark_done("telemetry:lab/../x", "k")
        assert [p.name for p in tmp_path.iterdir()] == ["checkpoints-telemetry_lab_.._x.json"]


SPLITS_YAML = """\
dev: {scenarios: [lab, dev2]}
test: {scenarios: [held]}
dev_sample: {scenario: lab, size: 4, attack_fraction: 0.5, label_method: m-v1, seed: 3}
"""


class TestFileSplitStore:
    def store(self, tmp_path: Path, text: str = SPLITS_YAML) -> FileSplitStore:
        config = tmp_path / "splits.yaml"
        config.write_text(text, encoding="utf-8")
        return FileSplitStore(config, tmp_path / "m.json", tmp_path / "splits.lock")

    def test_config_and_manifest_round_trip(self, tmp_path: Path) -> None:
        store = self.store(tmp_path)
        config = store.load_config()
        assert (config.dev_sample_size, config.seed) == (4, 3)
        assert store.load_manifest() is None
        assert store.load_locked_hash() is None
        manifest = SplitManifest(
            config.dev_scenarios, config.test_scenarios, "lab", ("a", "b"), "m-v1", 3
        )
        store.save_manifest(manifest)
        loaded = store.load_manifest()
        assert loaded is not None
        assert loaded.content_hash() == manifest.content_hash() == store.load_locked_hash()

    @pytest.mark.parametrize(
        "text", ["dev: {}\n", "::: not yaml", SPLITS_YAML.replace("0.5", "1.5")]
    )
    def test_invalid_config(self, tmp_path: Path, text: str) -> None:
        with pytest.raises(ConfigurationError):
            self.store(tmp_path, text).load_config()

    def test_real_config_is_valid(self) -> None:
        store = FileSplitStore(Path("config/splits.yaml"), Path("unused"), Path("unused"))
        config = store.load_config()
        assert not set(config.dev_scenarios) & set(config.test_scenarios)
        assert config.dev_sample_scenario in config.dev_scenarios


class TestMarkdownReport:
    def test_render_and_write(self, tmp_path: Path) -> None:
        alerts = [alert("a-1"), alert("a-2", description="pipe | in text")]
        labels = {"a-1": label("a-1", attack=True), "a-2": label("a-2", attack=False)}
        primary = summarise_scenario("lab", "m-v1", alerts, labels)
        empty = summarise_scenario("lab", "t-v1", [], {})
        report = DataReport(datetime(2031, 1, 1, tzinfo=UTC), (primary,), (empty,))
        text = render(report)
        assert "| lab | m-v1 | 2 | 1 | 1 | 0 | 50.0% | yes |" in text
        assert "Secondary labelling methods" in text
        assert "pipe \\| in text" in text
        path = tmp_path / "docs" / "data_report.md"
        assert MarkdownDataReportWriter(path).write(report) == str(path)
        assert path.read_text(encoding="utf-8") == text
