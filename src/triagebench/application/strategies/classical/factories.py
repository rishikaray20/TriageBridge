"""Factories that register the classical baselines in the `StrategyRegistry`.

Parameters (`StrategySpec.params`, from `config/strategies.yaml`):

- `escalate_all`: none.
- `severity_threshold`: `k` (int 0-16) or `tuned` (default): the k chosen by
  `tb baselines train`, read through `ClassicalDeps.severity_k`.
- `gbdt_classifier`: `model` (`latest`, default, or a model hash), `threshold` (optional
  override of the model's threshold) and `related_window_minutes` (optional; must equal the
  window the model was trained with, as a consistency check).
"""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from triagebench.application.baselines.features import FeatureSchema
from triagebench.application.strategies.classical.strategies import (
    MAX_SEVERITY_K,
    Clock,
    EscalateAllStrategy,
    GbdtClassifierStrategy,
    SeverityThresholdStrategy,
)
from triagebench.application.strategies.registry import StrategyRegistry, StrategySpec
from triagebench.domain.errors import ConfigurationError, IntegrityError, InvariantViolationError
from triagebench.ports.alerts import AlertSearch
from triagebench.ports.classifier import LATEST_MODEL, AlertClassifier
from triagebench.ports.strategy import TriageStrategy

ESCALATE_ALL = "escalate_all"
SEVERITY_THRESHOLD = "severity_threshold"
GBDT_CLASSIFIER = "gbdt_classifier"
CLASSICAL_KINDS = frozenset({ESCALATE_ALL, SEVERITY_THRESHOLD, GBDT_CLASSIFIER})
"""Strategy kinds without a language model (no seed or temperature)."""
TUNED = "tuned"
SCHEMA_KEY = "feature_schema"
SEVERITY_KEY = "severity_tuning"


@dataclass(frozen=True, slots=True)
class ClassicalDeps:
    """Collaborators of the classical baselines (wired in `bootstrap`)."""

    alert_search: AlertSearch
    # Loads a stored model by hash or `latest` (e.g. `LightGbmModelStore.load`).
    load_classifier: Callable[[str], AlertClassifier]
    # Returns the tuned severity k (e.g. `lambda: severity_k_from(store.load("latest"))`).
    severity_k: Callable[[], int]
    now: Callable[[], datetime]
    elapsed: Callable[[], float] = field(default=time.perf_counter)

    @property
    def clock(self) -> Clock:
        """The clocks as one value."""
        return Clock(self.now, self.elapsed)


def register_classical_strategies(registry: StrategyRegistry, deps: ClassicalDeps) -> None:
    """Register the factories for `escalate_all`, `severity_threshold` and `gbdt_classifier`."""

    def escalate_all(spec: StrategySpec, _model: str) -> TriageStrategy:
        return EscalateAllStrategy(spec.name, deps.clock)

    def severity(spec: StrategySpec, _model: str) -> TriageStrategy:
        return SeverityThresholdStrategy(spec.name, _severity_k(spec.params, deps), deps.clock)

    def gbdt(spec: StrategySpec, _model: str) -> TriageStrategy:
        return build_gbdt_strategy(spec, deps)

    registry.register(ESCALATE_ALL, escalate_all)
    registry.register(SEVERITY_THRESHOLD, severity)
    registry.register(GBDT_CLASSIFIER, gbdt)


def build_gbdt_strategy(spec: StrategySpec, deps: ClassicalDeps) -> GbdtClassifierStrategy:
    """Load the configured model and build the GBDT strategy.

    Raises:
        ConfigurationError: If a parameter is invalid or contradicts the model.
        IntegrityError: If the model's sidecar holds no usable feature schema.
    """
    params = spec.params
    ref = params.get("model", LATEST_MODEL)
    if not isinstance(ref, str) or not ref.strip():
        raise ConfigurationError(f"{spec.name}: `model` must be `latest` or a model hash")
    classifier = deps.load_classifier(ref)
    schema = feature_schema_of(classifier)
    _check_window(spec, schema)
    threshold = params.get("threshold")
    if threshold is not None and (
        isinstance(threshold, bool) or not isinstance(threshold, int | float)
    ):
        raise ConfigurationError(f"{spec.name}: `threshold` must be a number")
    return GbdtClassifierStrategy(
        spec.name,
        classifier,
        schema,
        deps.alert_search,
        deps.clock,
        None if threshold is None else float(threshold),
    )


def feature_schema_of(classifier: AlertClassifier) -> FeatureSchema:
    """The feature schema stored in a model's sidecar, checked against its feature names.

    Raises:
        IntegrityError: If the schema is missing, malformed or names other features.
    """
    info = classifier.info
    raw = info.metadata.get(SCHEMA_KEY)
    if not isinstance(raw, Mapping):
        raise IntegrityError(f"model {info.model_hash[:12]} has no feature schema")
    try:
        schema = FeatureSchema.from_dict(raw)
    except InvariantViolationError as exc:
        raise IntegrityError(f"model {info.model_hash[:12]}: {exc}") from exc
    if schema.feature_names != info.feature_names:
        raise IntegrityError(f"model {info.model_hash[:12]}: schema and model features differ")
    return schema


def severity_k_from(classifier: AlertClassifier) -> int:
    """The tuned severity k recorded in a model's sidecar by `tb baselines train`.

    Raises:
        ConfigurationError: If the model carries no tuned k.
    """
    info = classifier.info
    tuning = info.metadata.get(SEVERITY_KEY)
    k = tuning.get("k") if isinstance(tuning, Mapping) else None
    if isinstance(k, bool) or not isinstance(k, int):
        msg = f"model {info.model_hash[:12]} records no tuned severity k; set `k` explicitly"
        raise ConfigurationError(msg)
    return k


def _severity_k(params: Mapping[str, object], deps: ClassicalDeps) -> int:
    value = params.get("k", TUNED)
    if value == TUNED:
        return deps.severity_k()
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= MAX_SEVERITY_K:
        msg = f"severity_threshold: `k` must be `tuned` or an integer 0..{MAX_SEVERITY_K}"
        raise ConfigurationError(msg)
    return value


def _check_window(spec: StrategySpec, schema: FeatureSchema) -> None:
    minutes = spec.params.get("related_window_minutes")
    if minutes is None:
        return
    if isinstance(minutes, bool) or not isinstance(minutes, int | float):
        raise ConfigurationError(f"{spec.name}: `related_window_minutes` must be a number")
    if timedelta(minutes=minutes) != schema.related_window:
        trained = schema.related_window.total_seconds() / 60
        msg = f"{spec.name}: related_window_minutes={minutes}, model trained with {trained:g}"
        raise ConfigurationError(msg)
