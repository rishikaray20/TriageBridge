"""Label-dependent training and tuning of the classical baselines (ADR 0016).

`BaselineTrainingService` streams the alerts of the training scenarios, joins their
ground-truth labels, tunes the severity threshold k, trains the LightGBM model, stores it by
hash and validates both baselines on the validation scenario. Only dev scenarios are ever
read: the frozen split manifest (`SplitGuard.verify()`) is checked before anything else, and
any test-split or unassigned scenario is refused.

Labels stay in this package. What reaches the model store is a feature matrix with 0/1
targets and the label-free feature schema; strategies only ever see the stored model.
"""

from __future__ import annotations

import math
from array import array
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import timedelta

import structlog

from triagebench.application.baselines.features import (
    DEFAULT_RELATED_WINDOW,
    AlertTable,
    FeatureSchema,
    ScenarioRange,
)
from triagebench.application.splits import SplitGuard
from triagebench.domain.errors import ConfigurationError, IntegrityError, NotFoundError
from triagebench.domain.splits import SplitManifest, SplitName
from triagebench.ports.alerts import AlertSource
from triagebench.ports.classifier import (
    AlertClassifier,
    ClassifierStore,
    ClassifierTrainer,
    TrainedClassifier,
    TrainingMatrix,
)
from triagebench.ports.datasets import ScenarioCatalog
from triagebench.ports.ground_truth import GroundTruthRepository

DEFAULT_TRAIN_SCENARIOS = ("fox", "harrison", "santos")
DEFAULT_VALIDATION_SCENARIO = "russellmitchell"
SEVERITY_KS = tuple(range(17))
DEFAULT_MIN_CATEGORY_COUNT = 10
DEFAULT_THRESHOLD = 0.5
_PREDICT_CHUNK = 20_000
_TIE_TOLERANCE = 1e-12

log = structlog.get_logger(component="baselines-training")


class TestSplitRefusedError(ConfigurationError):
    """Training or tuning was asked to read a scenario outside the dev split."""

    __test__ = False  # not a pytest test class despite its name


@dataclass(frozen=True, slots=True)
class BinaryCounts:
    """Confusion counts with ESCALATE as the positive decision and attack as the positive class."""

    escalated_attacks: int = 0
    dismissed_attacks: int = 0
    dismissed_benign: int = 0
    escalated_benign: int = 0

    @classmethod
    def from_pairs(cls, pairs: Iterable[tuple[bool, bool]]) -> BinaryCounts:
        """Count `(is_attack, escalated)` pairs."""
        cells = [0, 0, 0, 0]
        for is_attack, escalated in pairs:
            cells[(0 if escalated else 1) if is_attack else (3 if escalated else 2)] += 1
        return cls(*cells)

    @property
    def alerts(self) -> int:
        """All counted alerts."""
        return self.attacks + self.benign

    @property
    def attacks(self) -> int:
        """Attack alerts."""
        return self.escalated_attacks + self.dismissed_attacks

    @property
    def benign(self) -> int:
        """Benign alerts."""
        return self.dismissed_benign + self.escalated_benign

    @property
    def attack_recall(self) -> float | None:
        """Share of attacks escalated (None without attacks)."""
        return self.escalated_attacks / self.attacks if self.attacks else None

    @property
    def specificity(self) -> float | None:
        """Share of benign alerts dismissed (None without benign alerts)."""
        return self.dismissed_benign / self.benign if self.benign else None

    @property
    def balanced_accuracy(self) -> float | None:
        """Mean of recall and specificity over the classes present (None if empty)."""
        return _mean([self.attack_recall, self.specificity])

    @property
    def dismissal_rate(self) -> float | None:
        """Share of all alerts dismissed: the analyst workload removed (None if empty)."""
        dismissed = self.dismissed_attacks + self.dismissed_benign
        return dismissed / self.alerts if self.alerts else None

    def to_dict(self) -> dict[str, object]:
        """JSON form with counts and rates."""
        return {
            "alerts": self.alerts,
            "attacks": self.attacks,
            "escalated_attacks": self.escalated_attacks,
            "dismissed_attacks": self.dismissed_attacks,
            "dismissed_benign": self.dismissed_benign,
            "escalated_benign": self.escalated_benign,
            "attack_recall": self.attack_recall,
            "specificity": self.specificity,
            "balanced_accuracy": self.balanced_accuracy,
            "dismissal_rate": self.dismissal_rate,
        }


def _mean(values: Iterable[float | None]) -> float | None:
    present = [value for value in values if value is not None]
    return sum(present) / len(present) if present else None


class LevelHistogram:
    """Alerts of one scenario counted by (rule level, is_attack); level None = no level."""

    def __init__(self) -> None:
        """Start empty."""
        self._cells: dict[int | None, list[int]] = {}

    def add(self, level: int | None, *, is_attack: bool) -> None:
        """Count one alert."""
        self._cells.setdefault(level, [0, 0])[int(is_attack)] += 1

    def counts_at(self, k: int) -> BinaryCounts:
        """Confusion counts of the severity baseline with threshold `k`."""
        cells = [0, 0, 0, 0]
        for level, (benign, attack) in self._cells.items():
            escalated = level is None or level >= k
            cells[0 if escalated else 1] += attack
            cells[3 if escalated else 2] += benign
        return BinaryCounts(*cells)


@dataclass(frozen=True, slots=True)
class SeverityRow:
    """Macro averages over the training scenarios for one k."""

    k: int
    macro_balanced_accuracy: float
    macro_attack_recall: float | None
    macro_dismissal_rate: float


@dataclass(frozen=True, slots=True)
class SeverityTuning:
    """The chosen k and the full table it was chosen from."""

    k: int
    rows: tuple[SeverityRow, ...]
    criterion: str = "max macro balanced accuracy over training scenarios; ties -> lower k"

    def to_dict(self) -> dict[str, object]:
        """JSON form stored in the model sidecar."""
        return {
            "k": self.k,
            "criterion": self.criterion,
            "table": [
                {
                    "k": row.k,
                    "macro_balanced_accuracy": row.macro_balanced_accuracy,
                    "macro_attack_recall": row.macro_attack_recall,
                    "macro_dismissal_rate": row.macro_dismissal_rate,
                }
                for row in self.rows
            ],
        }


def tune_severity(
    histograms: Mapping[str, LevelHistogram], ks: Sequence[int] = SEVERITY_KS
) -> SeverityTuning:
    """Choose k maximising the macro balanced accuracy; ties go to the lower (safer) k.

    Raises:
        ConfigurationError: If there are no scenarios or no candidate ks.
    """
    if not histograms or not ks:
        raise ConfigurationError("severity tuning needs scenarios and candidate ks")
    rows = tuple(_severity_row(histograms, k) for k in sorted(ks))
    best = rows[0]
    for row in rows[1:]:
        if row.macro_balanced_accuracy > best.macro_balanced_accuracy + _TIE_TOLERANCE:
            best = row
    return SeverityTuning(best.k, rows)


def _severity_row(histograms: Mapping[str, LevelHistogram], k: int) -> SeverityRow:
    counts = [histogram.counts_at(k) for histogram in histograms.values()]
    balanced = _mean(c.balanced_accuracy for c in counts)
    dismissal = _mean(c.dismissal_rate for c in counts)
    if balanced is None or dismissal is None:
        raise ConfigurationError("severity tuning needs at least one alert per scenario")
    return SeverityRow(k, balanced, _mean(c.attack_recall for c in counts), dismissal)


def scenario_balanced_weights(
    ranges: Sequence[ScenarioRange], targets: Sequence[int]
) -> array[float]:
    """Sample weights giving each scenario, and each class within it, an equal share.

    Within a scenario with both classes, each class carries half of the scenario's weight;
    a single-class scenario gives its whole share to that class. Weights are scaled so that
    their mean is 1, which keeps LightGBM's hessian-based leaf limits meaningful.
    """
    total = len(targets)
    weights = array("d", bytes(8 * total))
    for scope in ranges:
        attacks = sum(targets[scope.start : scope.end])
        per_class = {1: attacks, 0: scope.end - scope.start - attacks}
        classes = sum(1 for count in per_class.values() if count)
        for index in range(scope.start, scope.end):
            share = total / (len(ranges) * classes)
            weights[index] = share / per_class[targets[index]]
    return weights


@dataclass(frozen=True, slots=True)
class ScenarioCount:
    """Rows of one scenario by label."""

    scenario: str
    alerts: int
    attack: int
    benign: int


@dataclass(frozen=True, slots=True)
class BaselineTrainingRequest:
    """What to train on and how. Defaults follow ADR 0016."""

    train_scenarios: tuple[str, ...] = DEFAULT_TRAIN_SCENARIOS
    validation_scenario: str = DEFAULT_VALIDATION_SCENARIO
    related_window: timedelta = DEFAULT_RELATED_WINDOW
    min_category_count: int = DEFAULT_MIN_CATEGORY_COUNT
    threshold: float = DEFAULT_THRESHOLD
    allow_split_change: bool = False
    run_id: str = ""

    def __post_init__(self) -> None:
        """Training scenarios are distinct and disjoint from the validation scenario."""
        names = self.train_scenarios
        if not names or len(set(names)) != len(names):
            raise ConfigurationError("train scenarios must be given once each")
        if self.validation_scenario in names:
            raise ConfigurationError("the validation scenario cannot also be a train scenario")
        if not 0.0 <= self.threshold <= 1.0:
            raise ConfigurationError("threshold must be in [0, 1]")


@dataclass(frozen=True, slots=True)
class ValidationResult:
    """Both baselines on the validation scenario."""

    scenario: str
    gbdt: BinaryCounts
    severity: BinaryCounts


@dataclass(frozen=True, slots=True)
class BaselineTrainingReport:
    """Everything `tb baselines train` reports."""

    train_scenarios: tuple[str, ...]
    validation_scenario: str
    label_method: str
    rows: int
    scenario_counts: tuple[ScenarioCount, ...]
    severity: SeverityTuning
    model: TrainedClassifier
    validation: ValidationResult
    importances: tuple[tuple[str, float], ...] = field(default=())

    @property
    def model_hash(self) -> str:
        """The stored model's hash (the GBDT strategy's `model`)."""
        return self.model.model_hash

    def lines(self) -> tuple[str, ...]:
        """Human-readable summary for the CLI."""
        out = [
            f"label method: {self.label_method}",
            f"trained on {', '.join(self.train_scenarios)}: {self.rows:,} alerts",
            *(
                f"  {c.scenario}: {c.alerts:,} alerts, {c.attack:,} attack, {c.benign:,} benign"
                for c in self.scenario_counts
            ),
            f"severity k = {self.severity.k} ({self.severity.criterion})",
            "  k  macro_bal_acc  macro_recall  macro_dismissal",
            *(
                f"  {r.k:>2} {r.macro_balanced_accuracy:>14.4f} "
                f"{_fmt(r.macro_attack_recall):>13} {r.macro_dismissal_rate:>16.4f}"
                for r in self.severity.rows
            ),
            f"gbdt model {self.model_hash} (threshold {self.model.threshold})",
            "  feature importances (gain):",
            *(f"    {name}: {gain:.1f}" for name, gain in self.importances),
            f"validation on {self.validation_scenario}:",
            f"  gbdt: {_summary(self.validation.gbdt)}",
            f"  severity k={self.severity.k}: {_summary(self.validation.severity)}",
        ]
        return tuple(out)


def _fmt(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.4f}"


def _summary(counts: BinaryCounts) -> str:
    return (
        f"recall {_fmt(counts.attack_recall)}, balanced accuracy "
        f"{_fmt(counts.balanced_accuracy)}, dismissal rate {_fmt(counts.dismissal_rate)}, "
        f"missed attacks {counts.dismissed_attacks:,} of {counts.attacks:,}"
    )


@dataclass(slots=True)
class _Loaded:
    table: AlertTable = field(default_factory=AlertTable)
    targets: array[int] = field(default_factory=lambda: array("B"))
    histograms: dict[str, LevelHistogram] = field(default_factory=dict)


def refuse_non_dev(manifest: SplitManifest, scenarios: Iterable[str]) -> None:
    """Raise unless every scenario belongs to the frozen dev split.

    Raises:
        TestSplitRefusedError: For a test-split or unassigned scenario.
    """
    for name in scenarios:
        split = manifest.split_of(name)
        if split is not SplitName.DEV:
            where = "the test split" if split is SplitName.TEST else "no split"
            msg = f"refusing to read {name!r}: it belongs to {where}; baselines use dev only"
            raise TestSplitRefusedError(msg)


class BaselineTrainingService:
    """Trains the GBDT baseline and tunes the severity baseline on dev scenarios only."""

    def __init__(
        self,
        catalog: ScenarioCatalog,
        alerts: AlertSource,
        labels: GroundTruthRepository,
        guard: SplitGuard,
        trainer: ClassifierTrainer,
        store: ClassifierStore,
    ) -> None:
        """Wire the scenario catalogue, alert source, labels, split guard, trainer and store."""
        self._catalog = catalog
        self._alerts = alerts
        self._labels = labels
        self._guard = guard
        self._trainer = trainer
        self._store = store

    def train(self, request: BaselineTrainingRequest | None = None) -> BaselineTrainingReport:
        """Train, store and validate; see the module docstring.

        Raises:
            SplitChangedError: If the frozen splits changed (and changes are not allowed).
            TestSplitRefusedError: If a requested scenario is not a dev scenario.
            IntegrityError: If alerts and labels do not match one-to-one.
            NotFoundError: If a scenario has no labels.
        """
        request = request or BaselineTrainingRequest()
        manifest = self._guard.verify(allow_change=request.allow_split_change)
        refuse_non_dev(manifest, (*request.train_scenarios, request.validation_scenario))
        bound = log.bind(run_id=request.run_id, label_method=manifest.label_method)
        loaded = self._load(request.train_scenarios, manifest.label_method)
        schema = loaded.table.schema(request.related_window, request.min_category_count)
        tuning = tune_severity(loaded.histograms)
        counts = _scenario_counts(loaded)
        info = self._fit_and_save(loaded, schema, tuning, request, manifest.label_method)
        del loaded
        bound.info(
            "baselines.trained",
            model_hash=info.model_hash,
            severity_k=tuning.k,
            importances=dict(info.importances),
        )
        validation = self._validate(request, manifest.label_method, info.model_hash, tuning.k)
        bound.info(
            "baselines.validated",
            scenario=validation.scenario,
            gbdt=validation.gbdt.to_dict(),
            severity=validation.severity.to_dict(),
        )
        return BaselineTrainingReport(
            train_scenarios=request.train_scenarios,
            validation_scenario=request.validation_scenario,
            label_method=manifest.label_method,
            rows=sum(c.alerts for c in counts),
            scenario_counts=counts,
            severity=tuning,
            model=info,
            validation=validation,
            importances=tuple(sorted(info.importances.items(), key=lambda kv: (-kv[1], kv[0]))),
        )

    def _fit_and_save(
        self,
        loaded: _Loaded,
        schema: FeatureSchema,
        tuning: SeverityTuning,
        request: BaselineTrainingRequest,
        label_method: str,
    ) -> TrainedClassifier:
        table = loaded.table
        matrix = TrainingMatrix(
            feature_names=schema.feature_names,
            categorical_features=schema.categorical_features,
            values=table.matrix(schema, table.related_counts(schema.related_window)),
            targets=loaded.targets,
            weights=scenario_balanced_weights(table.scenario_ranges(), loaded.targets),
        )
        artifact = self._trainer.fit(matrix)
        del matrix
        metadata = {
            "feature_schema": schema.to_dict(),
            "severity_tuning": tuning.to_dict(),
            "training": {
                "train_scenarios": list(request.train_scenarios),
                "validation_scenario": request.validation_scenario,
                "label_method": label_method,
                "min_category_count": request.min_category_count,
                "sample_weighting": "per-scenario, class-balanced within scenario, mean 1",
                "scenario_counts": [
                    {"scenario": c.scenario, "alerts": c.alerts, "attack": c.attack}
                    for c in _scenario_counts(loaded)
                ],
            },
        }
        return self._store.save(artifact, request.threshold, metadata)

    def _validate(
        self, request: BaselineTrainingRequest, label_method: str, model_ref: str, k: int
    ) -> ValidationResult:
        classifier = self._store.load(model_ref)
        schema = FeatureSchema.from_dict(_schema_dict(classifier))
        loaded = self._load((request.validation_scenario,), label_method)
        table = loaded.table
        values = table.matrix(schema, table.related_counts(schema.related_window))
        scores = _predict(classifier, values, len(schema.feature_names))
        threshold = classifier.info.threshold
        gbdt = BinaryCounts.from_pairs(
            (bool(target), score >= threshold)
            for target, score in zip(loaded.targets, scores, strict=True)
        )
        severity = loaded.histograms[request.validation_scenario].counts_at(k)
        return ValidationResult(request.validation_scenario, gbdt, severity)

    def _load(self, names: Sequence[str], label_method: str) -> _Loaded:
        loaded = _Loaded()
        for name in names:
            loaded.histograms[name] = self._load_scenario(name, label_method, loaded)
        return loaded

    def _load_scenario(self, name: str, label_method: str, loaded: _Loaded) -> LevelHistogram:
        labels = {
            label.alert_id: label.is_attack
            for label in self._labels.iter_labels(label_method, name)
        }
        if not labels:
            raise NotFoundError(f"no {label_method} labels for {name}; build labels first")
        histogram = LevelHistogram()
        for alert in self._alerts.iter_alerts(self._catalog.get(name)):
            slim = alert.without_raw()
            is_attack = labels.pop(slim.id, None)
            if is_attack is None:
                raise IntegrityError(f"{name}: alert {slim.id} has no {label_method} label")
            loaded.table.add(slim)
            loaded.targets.append(int(is_attack))
            histogram.add(slim.severity_level, is_attack=is_attack)
        if labels:
            raise IntegrityError(f"{name}: {len(labels)} labels have no alert")
        return histogram


def _scenario_counts(loaded: _Loaded) -> tuple[ScenarioCount, ...]:
    counts: list[ScenarioCount] = []
    for scope in loaded.table.scenario_ranges():
        attack = sum(loaded.targets[scope.start : scope.end])
        alerts = scope.end - scope.start
        counts.append(ScenarioCount(scope.scenario, alerts, attack, alerts - attack))
    return tuple(counts)


def _schema_dict(classifier: AlertClassifier) -> Mapping[str, object]:
    raw = classifier.info.metadata.get("feature_schema")
    if not isinstance(raw, Mapping):
        raise IntegrityError("stored model has no feature schema")
    return raw


def _predict(classifier: AlertClassifier, values: array[float], width: int) -> list[float]:
    rows = len(values) // width
    scores: list[float] = []
    for start in range(0, rows, _PREDICT_CHUNK):
        stop = min(rows, start + _PREDICT_CHUNK)
        chunk = [values[i * width : (i + 1) * width] for i in range(start, stop)]
        scores.extend(classifier.predict_proba(chunk))
    if any(math.isnan(score) for score in scores):
        raise IntegrityError("the model returned NaN scores")
    return scores
