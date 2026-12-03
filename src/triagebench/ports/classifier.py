"""Ports for the classical gradient-boosting baseline (no labels at inference time).

`AlertClassifier` is all a triage strategy needs. `ClassifierTrainer` and `ClassifierStore`
are used only by the label-dependent training code in `triagebench.evaluation`; they take
features, targets and weights as plain numbers and never see a label object.
"""

from __future__ import annotations

from array import array
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Protocol

from triagebench.domain.errors import InvariantViolationError
from triagebench.domain.frozen import freeze_mapping

LATEST_MODEL = "latest"
"""Reference that selects the most recently saved model of a store."""


@dataclass(frozen=True, slots=True)
class TrainedClassifier:
    """A persisted model: its content hash, feature names and importances.

    `metadata` carries the JSON sidecar stored with the model (feature vocabularies, related-
    alert window, training summary); strategies rebuild their feature encoder from it.
    """

    model_hash: str
    feature_names: tuple[str, ...]
    importances: Mapping[str, float]
    threshold: float
    # JSON sidecar content (frozen on construction).
    metadata: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        """Check the threshold and freeze the mappings."""
        if not 0.0 <= self.threshold <= 1.0:
            raise InvariantViolationError("classifier threshold must be in [0, 1]")
        object.__setattr__(self, "importances", freeze_mapping(self.importances))
        object.__setattr__(self, "metadata", freeze_mapping(self.metadata))


class AlertClassifier(Protocol):
    """Scores numeric feature vectors with a trained model."""

    @property
    def info(self) -> TrainedClassifier:
        """Hash, features and decision threshold of the loaded model."""
        ...

    def predict_proba(self, rows: Sequence[Sequence[float]]) -> tuple[float, ...]:
        """Probability of the positive (escalate) class for each row."""
        ...


@dataclass(frozen=True, slots=True)
class TrainingMatrix:
    """Training rows as compact standard-library arrays (bounded memory for ~1 M rows).

    `values` is row-major float32 (`array("f")`) with `len(feature_names)` columns; `targets`
    holds 0/1 (`array("B")`) and `weights` non-negative float64 (`array("d")`).
    """

    feature_names: tuple[str, ...]
    categorical_features: tuple[str, ...]
    values: array[float]
    targets: array[int]
    weights: array[float]

    def __post_init__(self) -> None:
        """Check typecodes, shapes and that categorical features are known features."""
        if not self.feature_names:
            raise InvariantViolationError("a training matrix needs at least one feature")
        if (self.values.typecode, self.targets.typecode, self.weights.typecode) != ("f", "B", "d"):
            raise InvariantViolationError("expected array typecodes f (values), B, d")
        rows = len(self.targets)
        if len(self.values) != rows * len(self.feature_names) or len(self.weights) != rows:
            raise InvariantViolationError("values, targets and weights disagree on row count")
        if not set(self.categorical_features) <= set(self.feature_names):
            raise InvariantViolationError("categorical features must be feature names")

    @property
    def rows(self) -> int:
        """Number of training rows."""
        return len(self.targets)


@dataclass(frozen=True, slots=True)
class ModelArtifact:
    """A trained, not yet persisted model in its text serialisation (never a pickle)."""

    text: str
    feature_names: tuple[str, ...]
    # Feature name -> importance (total gain), frozen on construction.
    importances: Mapping[str, float]
    importance_type: str = "gain"

    def __post_init__(self) -> None:
        """Require model text and freeze the importances."""
        if not self.text.strip():
            raise InvariantViolationError("a model artifact needs its serialised text")
        object.__setattr__(self, "importances", freeze_mapping(self.importances))


class ClassifierTrainer(Protocol):
    """Fits a binary classifier on a training matrix (deterministically)."""

    def fit(self, matrix: TrainingMatrix) -> ModelArtifact:
        """Train and return the serialised model with its feature importances."""
        ...


class ClassifierStore(Protocol):
    """Persists models by content hash and loads them back with hash verification."""

    def save(
        self, artifact: ModelArtifact, threshold: float, metadata: Mapping[str, object]
    ) -> TrainedClassifier:
        """Store the model and its JSON sidecar; the result's hash names both."""
        ...

    def load(self, ref: str = LATEST_MODEL) -> AlertClassifier:
        """Load a model by hash (or `latest`); raise `IntegrityError` on a hash mismatch."""
        ...

    def list_models(self) -> tuple[TrainedClassifier, ...]:
        """All stored models, oldest first."""
        ...
