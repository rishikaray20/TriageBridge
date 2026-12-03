from __future__ import annotations

import inspect
import json
import random
from array import array
from pathlib import Path

import pytest

from tests.builders import T0
from triagebench.adapters.classifier import lightgbm_store
from triagebench.adapters.classifier.lightgbm_store import (
    LightGbmModelStore,
    LightGbmTrainer,
    model_hash,
)
from triagebench.domain.errors import ConfigurationError, IntegrityError, NotFoundError
from triagebench.ports.classifier import ModelArtifact, TrainingMatrix

pytestmark = pytest.mark.unit

NAMES = ("rule_id", "level", "noise")


def _matrix(rows: int = 400, seed: int = 3) -> TrainingMatrix:
    rng = random.Random(seed)  # noqa: S311 - synthetic data, not cryptography
    values: array[float] = array("f")
    targets: array[int] = array("B")
    for _ in range(rows):
        rule, level = rng.randint(1, 4), rng.randint(0, 15)
        values.extend((float(rule), float(level), rng.random()))
        targets.append(int(rule == 2 or level > 11))
    weights = array("d", [1.0] * rows)
    return TrainingMatrix(NAMES, ("rule_id",), values, targets, weights)


@pytest.fixture(scope="module")
def artifact() -> ModelArtifact:
    return LightGbmTrainer(num_boost_round=15, num_threads=1).fit(_matrix())


def _store(root: Path) -> LightGbmModelStore:
    return LightGbmModelStore(root, now=lambda: T0)


def test_training_is_deterministic(artifact: ModelArtifact) -> None:
    again = LightGbmTrainer(num_boost_round=15, num_threads=1).fit(_matrix())
    assert again.text == artifact.text
    assert artifact.feature_names == NAMES
    assert artifact.importance_type == "gain"
    assert artifact.importances["rule_id"] > artifact.importances["noise"]


def test_round_trip_predicts_identically(tmp_path: Path, artifact: ModelArtifact) -> None:
    store = _store(tmp_path)
    info = store.save(artifact, 0.5, {"feature_schema": {"version": "v"}})
    loaded = store.load(info.model_hash)
    latest = store.load()
    rows = [(2.0, 3.0, 0.1), (1.0, 3.0, 0.1), (0.0, float("nan"), 0.5)]
    scores = loaded.predict_proba(rows)
    assert scores == latest.predict_proba(rows)
    assert scores[0] > 0.5 > scores[1]
    assert loaded.info == info
    assert loaded.info.metadata["feature_schema"] == {"version": "v"}
    assert loaded.predict_proba([]) == ()


def test_hash_covers_model_and_sidecar(tmp_path: Path, artifact: ModelArtifact) -> None:
    first = _store(tmp_path).save(artifact, 0.5, {})
    second = _store(tmp_path).save(artifact, 0.4, {})
    assert first.model_hash != second.model_hash
    again = _store(tmp_path).save(artifact, 0.5, {})
    assert again.model_hash == first.model_hash
    listed = _store(tmp_path).list_models()
    assert [m.model_hash for m in listed] == [first.model_hash, second.model_hash]
    assert _store(tmp_path).load().info.model_hash == first.model_hash


@pytest.mark.parametrize("suffix", [".model.txt", ".json"])
def test_tampering_is_detected(tmp_path: Path, artifact: ModelArtifact, suffix: str) -> None:
    info = _store(tmp_path).save(artifact, 0.5, {})
    path = tmp_path / f"{info.model_hash}{suffix}"
    content = path.read_bytes().decode("utf-8")
    edited = content.replace("0.5", "0.25") if suffix == ".json" else content + "\n"
    path.write_bytes(edited.encode("utf-8"))
    with pytest.raises(IntegrityError):
        _store(tmp_path).load(info.model_hash)


def test_sidecar_naming_another_model_is_rejected(tmp_path: Path, artifact: ModelArtifact) -> None:
    info = _store(tmp_path).save(artifact, 0.5, {})
    path = tmp_path / f"{info.model_hash}.json"
    sidecar = json.loads(path.read_text(encoding="utf-8"))
    sidecar["model_hash"] = "0" * 64
    path.write_text(json.dumps(sidecar), encoding="utf-8")
    with pytest.raises(IntegrityError, match="another model"):
        _store(tmp_path).load(info.model_hash)


def test_files_are_text_not_pickle(tmp_path: Path, artifact: ModelArtifact) -> None:
    info = _store(tmp_path).save(artifact, 0.5, {})
    for path in tmp_path.iterdir():
        raw = path.read_bytes()
        assert not raw.startswith(b"\x80")
        raw.decode("utf-8")
    assert (
        (tmp_path / f"{info.model_hash}.model.txt").read_text(encoding="utf-8").startswith("tree")
    )
    source = inspect.getsource(lightgbm_store)
    assert "pickle" not in source.replace("no pickle", "").replace("nothing is pickled", "")
    assert "joblib" not in source


def test_missing_and_invalid_references(tmp_path: Path, artifact: ModelArtifact) -> None:
    store = _store(tmp_path)
    with pytest.raises(NotFoundError):
        store.load()
    assert store.list_models() == ()
    with pytest.raises(ConfigurationError):
        store.load("not-a-hash")
    with pytest.raises(NotFoundError):
        store.load("a" * 64)
    store.save(artifact, 0.5, {})
    (tmp_path / "index.jsonl").write_text("{broken\n", encoding="utf-8")
    with pytest.raises(IntegrityError):
        store.load()


def test_unparsable_model_text_is_an_integrity_error(tmp_path: Path) -> None:
    fake = ModelArtifact("not a model", ("x",), {"x": 1.0})
    info = _store(tmp_path).save(fake, 0.5, {})
    with pytest.raises(IntegrityError, match="cannot be parsed"):
        _store(tmp_path).load(info.model_hash)


def test_malformed_sidecar_is_an_integrity_error(tmp_path: Path, artifact: ModelArtifact) -> None:
    info = _store(tmp_path).save(artifact, 0.5, {})
    path = tmp_path / f"{info.model_hash}.json"
    sidecar = json.loads(path.read_text(encoding="utf-8"))
    sidecar["metadata"] = []
    text = artifact.text
    path.write_text(json.dumps(sidecar), encoding="utf-8")
    assert model_hash(text, sidecar) != info.model_hash
    path.write_bytes(b"\xff")
    with pytest.raises(IntegrityError):
        _store(tmp_path).load(info.model_hash)


def test_prediction_rejects_wrong_width(tmp_path: Path, artifact: ModelArtifact) -> None:
    info = _store(tmp_path).save(artifact, 0.5, {})
    with pytest.raises(IntegrityError):
        _store(tmp_path).load(info.model_hash).predict_proba([(1.0, 2.0)])


def test_trainer_validates_its_settings() -> None:
    with pytest.raises(ConfigurationError):
        LightGbmTrainer(num_boost_round=0)
    params = LightGbmTrainer(num_boost_round=5, seed=9).params
    assert params["deterministic"] is True
    assert params["seed"] == 9
    assert params["num_boost_round"] == 5
