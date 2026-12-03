"""LightGBM baseline: deterministic trainer, text model store keyed by hash, classifier.

Only LightGBM's native API is used (`lightgbm.train`, `Booster`); scikit-learn cannot be
imported on the development machine (Smart App Control, ADR 0016). Models are stored as
LightGBM text (`Booster.model_to_string`) next to a JSON sidecar; nothing is pickled.
Verified API: `docs/notes/lightgbm.md`.

Store layout under the root directory:

- `<hash>.model.txt`: the LightGBM text model;
- `<hash>.json`: the sidecar (feature names, importances, threshold, metadata, hash);
- `index.jsonl`: one line per save (`{"model_hash": ..., "saved_at": ...}`); the last line
  is `latest`.

`<hash>` is the SHA-256 of the model text, a NUL byte and the canonical JSON of the sidecar
without its `model_hash` field, so editing either file is detected on load.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Final

import lightgbm as lgb
import numpy as np
import structlog
from lightgbm.basic import LightGBMError

from triagebench.domain.errors import (
    ConfigurationError,
    ExternalServiceError,
    IntegrityError,
    NotFoundError,
)
from triagebench.domain.frozen import thaw
from triagebench.ports.classifier import (
    LATEST_MODEL,
    ModelArtifact,
    TrainedClassifier,
    TrainingMatrix,
)

MODEL_FORMAT: Final = "lightgbm-text-v1"
IMPORTANCE_TYPE: Final = "gain"
_HASH = re.compile(r"^[0-9a-f]{64}$")
_INDEX = "index.jsonl"
_MATRIX_DIMS = 2

log = structlog.get_logger(component="lightgbm-store")


def default_params(seed: int, num_threads: int) -> dict[str, object]:
    """LightGBM training parameters (see docs/notes/lightgbm.md for each one)."""
    return {
        "objective": "binary",
        "learning_rate": 0.1,
        "num_leaves": 31,
        "min_data_in_leaf": 20,
        "max_cat_to_onehot": 4,
        "deterministic": True,
        "force_row_wise": True,
        "seed": seed,
        "num_threads": num_threads,
        "verbosity": -1,
    }


class LightGbmTrainer:
    """`ClassifierTrainer` with LightGBM's native `train` (deterministic, CPU)."""

    def __init__(
        self, *, num_boost_round: int = 200, seed: int = 20260101, num_threads: int = 2
    ) -> None:
        """Fix the number of trees, the seed and the thread count (all affect the model)."""
        if num_boost_round < 1 or num_threads < 1:
            raise ConfigurationError("num_boost_round and num_threads must be >= 1")
        self._rounds = num_boost_round
        self._params = default_params(seed, num_threads)

    @property
    def params(self) -> Mapping[str, object]:
        """The LightGBM parameters used for training."""
        return dict(self._params, num_boost_round=self._rounds)

    def fit(self, matrix: TrainingMatrix) -> ModelArtifact:
        """Train on `matrix` and return the text model with gain importances.

        Raises:
            ExternalServiceError: If LightGBM fails.
        """
        columns = len(matrix.feature_names)
        # Zero-copy views over the stdlib arrays; LightGBM reads float32 directly.
        values = np.frombuffer(matrix.values, dtype=np.float32).reshape(matrix.rows, columns)
        targets = np.frombuffer(matrix.targets, dtype=np.uint8).astype(np.float32)
        weights = np.frombuffer(matrix.weights, dtype=np.float64)
        try:
            dataset = lgb.Dataset(
                values,
                label=targets,
                weight=weights,
                feature_name=list(matrix.feature_names),
                categorical_feature=list(matrix.categorical_features),
                params=dict(self._params),
                free_raw_data=True,
            )
            booster = lgb.train(dict(self._params), dataset, num_boost_round=self._rounds)
            gains = booster.feature_importance(importance_type=IMPORTANCE_TYPE)
            text = booster.model_to_string()
        except LightGBMError as exc:
            raise ExternalServiceError(f"LightGBM training failed: {exc}") from exc
        importances = {
            name: float(gain) for name, gain in zip(booster.feature_name(), gains, strict=True)
        }
        return ModelArtifact(text, tuple(booster.feature_name()), importances, IMPORTANCE_TYPE)


class LightGbmClassifier:
    """`AlertClassifier` over a loaded LightGBM booster."""

    def __init__(self, booster: lgb.Booster, info: TrainedClassifier) -> None:
        """Wrap a booster whose features match `info.feature_names`."""
        self._booster = booster
        self._info = info

    @property
    def info(self) -> TrainedClassifier:
        """Hash, features, importances, threshold and sidecar metadata."""
        return self._info

    def predict_proba(self, rows: Sequence[Sequence[float]]) -> tuple[float, ...]:
        """Probability of the escalate class for each row.

        Raises:
            IntegrityError: If a row has the wrong number of features.
            ExternalServiceError: If LightGBM fails.
        """
        if not rows:
            return ()
        data = np.asarray(rows, dtype=np.float64)
        if data.ndim != _MATRIX_DIMS or data.shape[1] != len(self._info.feature_names):
            msg = f"expected rows of {len(self._info.feature_names)} features, got {data.shape}"
            raise IntegrityError(msg)
        try:
            scores = self._booster.predict(data)
        except LightGBMError as exc:
            raise ExternalServiceError(f"LightGBM prediction failed: {exc}") from exc
        if not isinstance(scores, np.ndarray):
            raise ExternalServiceError("LightGBM returned a sparse prediction")
        return tuple(float(score) for score in scores.ravel())


def model_hash(text: str, sidecar: Mapping[str, object]) -> str:
    """SHA-256 of the model text and the canonical sidecar JSON (without `model_hash`)."""
    body = {key: value for key, value in sidecar.items() if key != "model_hash"}
    canonical = json.dumps(thaw(body), sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    digest = hashlib.sha256(text.encode("utf-8"))
    digest.update(b"\0")
    digest.update(canonical.encode("utf-8"))
    return digest.hexdigest()


class LightGbmModelStore:
    """`ClassifierStore` on the local file system (text model + JSON sidecar, no pickle)."""

    def __init__(self, root: Path, now: Callable[[], datetime]) -> None:
        """Store models under `root` (created on first save); `now` stamps the index."""
        self._root = root
        self._now = now

    def save(
        self, artifact: ModelArtifact, threshold: float, metadata: Mapping[str, object]
    ) -> TrainedClassifier:
        """Write the model and sidecar, append to the index and return the model's info.

        Raises:
            ExternalServiceError: If the files cannot be written.
        """
        sidecar: dict[str, object] = {
            "format": MODEL_FORMAT,
            "feature_names": list(artifact.feature_names),
            "importance_type": artifact.importance_type,
            "importances": thaw(artifact.importances),
            "threshold": threshold,
            "metadata": thaw(metadata),
        }
        digest = model_hash(artifact.text, sidecar)
        sidecar["model_hash"] = digest
        info = _info_from(sidecar, digest)
        try:
            self._root.mkdir(parents=True, exist_ok=True)
            _write_atomic(self._root / f"{digest}.model.txt", artifact.text)
            _write_atomic(self._root / f"{digest}.json", _pretty(sidecar))
            entry = {"model_hash": digest, "saved_at": self._now().isoformat()}
            with (self._root / _INDEX).open("a", encoding="utf-8", newline="\n") as handle:
                handle.write(json.dumps(entry, sort_keys=True) + "\n")
        except OSError as exc:
            raise ExternalServiceError(f"cannot write model {digest[:12]}: {exc}") from exc
        log.info("model.saved", model_hash=digest, importances=dict(artifact.importances))
        return info

    def load(self, ref: str = LATEST_MODEL) -> LightGbmClassifier:
        """Load a model by full hash or `latest`, verifying its hash.

        Raises:
            NotFoundError: If no such model exists.
            IntegrityError: If the files do not match their hash or cannot be parsed.
        """
        digest = self._resolve(ref)
        text, sidecar = self._read(digest)
        try:
            booster = lgb.Booster(model_str=text)
        except LightGBMError as exc:
            raise IntegrityError(f"model {digest[:12]} cannot be parsed: {exc}") from exc
        info = _info_from(sidecar, digest)
        if tuple(booster.feature_name()) != info.feature_names:
            raise IntegrityError(f"model {digest[:12]}: sidecar and model features differ")
        return LightGbmClassifier(booster, info)

    def list_models(self) -> tuple[TrainedClassifier, ...]:
        """Every saved model (verified), oldest first by first save."""
        models: list[TrainedClassifier] = []
        for digest in dict.fromkeys(self._index()):
            _, sidecar = self._read(digest)
            models.append(_info_from(sidecar, digest))
        return tuple(models)

    def _resolve(self, ref: str) -> str:
        if ref == LATEST_MODEL:
            index = self._index()
            if not index:
                raise NotFoundError(f"no trained model in {self._root}; run `tb baselines train`")
            return index[-1]
        if not _HASH.fullmatch(ref):
            raise ConfigurationError(f"model reference must be `latest` or a SHA-256, got {ref!r}")
        return ref

    def _index(self) -> list[str]:
        path = self._root / _INDEX
        if not path.is_file():
            return []
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
            return [str(json.loads(line)["model_hash"]) for line in lines if line.strip()]
        except (json.JSONDecodeError, KeyError, TypeError) as exc:
            raise IntegrityError(f"model index {path} is malformed") from exc

    def _read(self, digest: str) -> tuple[str, dict[str, object]]:
        model_path = self._root / f"{digest}.model.txt"
        sidecar_path = self._root / f"{digest}.json"
        if not model_path.is_file() or not sidecar_path.is_file():
            raise NotFoundError(f"model {digest[:12]} not found in {self._root}")
        try:
            text = model_path.read_bytes().decode("utf-8")
            sidecar = json.loads(sidecar_path.read_bytes().decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise IntegrityError(f"sidecar of model {digest[:12]} cannot be decoded") from exc
        if not isinstance(sidecar, dict) or sidecar.get("model_hash") != digest:
            raise IntegrityError(f"sidecar of model {digest[:12]} names another model")
        if model_hash(text, sidecar) != digest:
            raise IntegrityError(f"model {digest[:12]} does not match its hash (files changed)")
        return text, sidecar


def _info_from(sidecar: Mapping[str, object], digest: str) -> TrainedClassifier:
    names = sidecar.get("feature_names")
    importances = sidecar.get("importances")
    threshold = sidecar.get("threshold")
    metadata = sidecar.get("metadata")
    if not (
        isinstance(names, list)
        and isinstance(importances, dict)
        and isinstance(metadata, dict)
        and isinstance(threshold, int | float)
    ):
        raise IntegrityError(f"sidecar of model {digest[:12]} is incomplete or malformed")
    return TrainedClassifier(
        model_hash=digest,
        feature_names=tuple(str(name) for name in names),
        importances={str(key): float(value) for key, value in importances.items()},
        threshold=float(threshold),
        metadata=metadata,
    )


def _pretty(sidecar: Mapping[str, object]) -> str:
    return json.dumps(sidecar, sort_keys=True, indent=2, ensure_ascii=False) + "\n"


def _write_atomic(path: Path, text: str) -> None:
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_bytes(text.encode("utf-8"))
    temporary.replace(path)
