from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import replace
from datetime import datetime, timedelta

import pytest

from tests.builders import T0, WEB, alert
from tests.fakes_baselines import FailingAlertSearch, FixedScoreClassifier, InMemoryAlertSearch
from tests.fakes_ledger import InMemoryLedger
from triagebench.application.baselines.features import FeatureSchema
from triagebench.application.strategies.classical.factories import (
    ClassicalDeps,
    feature_schema_of,
    register_classical_strategies,
    severity_k_from,
)
from triagebench.application.strategies.classical.strategies import (
    Clock,
    GbdtClassifierStrategy,
    SeverityThresholdStrategy,
)
from triagebench.application.strategies.registry import StrategyRegistry, StrategySpec
from triagebench.domain.alert import Alert
from triagebench.domain.errors import ConfigurationError, ExternalServiceError, IntegrityError
from triagebench.domain.ledger import EntryKind
from triagebench.domain.triage import ForcedCause, TriageDecision
from triagebench.ports.classifier import AlertClassifier
from triagebench.ports.strategy import RunContext

pytestmark = pytest.mark.unit

SCHEMA = FeatureSchema(
    rule_ids=("5710",), hosts=("web-1",), groups=("sshd",), related_window=timedelta(hours=1)
)
METADATA: dict[str, object] = {
    "feature_schema": SCHEMA.to_dict(),
    "severity_tuning": {"k": 7, "table": []},
}


def _clock() -> Clock:
    ticks = iter(float(n) for n in range(1000))
    return Clock(now=lambda: T0, elapsed=lambda: next(ticks))


def _context() -> tuple[RunContext, InMemoryLedger]:
    ledger = InMemoryLedger()
    return RunContext(run_id="run-1", ledger=ledger), ledger


def _classifier(
    score: float = 0.8, metadata: dict[str, object] | None = None
) -> FixedScoreClassifier:
    return FixedScoreClassifier(
        SCHEMA.feature_names, METADATA if metadata is None else metadata, lambda _row: score
    )


def _deps(classifier: AlertClassifier | None = None, alerts: Sequence[Alert] = ()) -> ClassicalDeps:
    model = classifier or _classifier()
    loaded: list[str] = []

    def load(ref: str) -> AlertClassifier:
        loaded.append(ref)
        return model

    return ClassicalDeps(
        alert_search=InMemoryAlertSearch(alerts),
        load_classifier=load,
        severity_k=lambda: severity_k_from(model),
        now=lambda: T0,
    )


def _registry(*specs: StrategySpec, deps: ClassicalDeps | None = None) -> StrategyRegistry:
    registry = StrategyRegistry(specs)
    register_classical_strategies(registry, deps or _deps())
    return registry


def test_escalate_all_escalates_and_records_a_decision() -> None:
    strategy = _registry(StrategySpec("all", "escalate_all")).build("all", "ignored")
    context, ledger = _context()
    outcome = strategy.triage(alert(), context)
    assert outcome.decision is TriageDecision.ESCALATE
    assert (outcome.steps, outcome.score, outcome.forced) == (0, None, False)
    assert (strategy.name, strategy.model) == ("all", "none")
    [entry] = ledger.entries
    assert entry.kind is EntryKind.DECISION
    assert (entry.decision, entry.run_id, entry.strategy) == ("escalate", "run-1", "all")


@pytest.mark.parametrize(
    ("level", "decision"),
    [(None, TriageDecision.ESCALATE), (7, TriageDecision.ESCALATE), (6, TriageDecision.DISMISS)],
)
def test_severity_threshold_decides_on_level(level: int | None, decision: TriageDecision) -> None:
    strategy = SeverityThresholdStrategy("sev", 7, _clock())
    context, ledger = _context()
    outcome = strategy.triage(replace(alert(), severity_level=level), context)
    assert outcome.decision is decision
    assert (strategy.model, strategy.k) == ("severity-k7", 7)
    assert ledger.entries[0].data["k"] == 7
    assert ledger.entries[0].data["severity_level"] == level
    assert outcome.seconds == 1.0


def test_severity_k_comes_from_tuning_or_params() -> None:
    registry = _registry(
        StrategySpec("tuned", "severity_threshold"),
        StrategySpec("fixed", "severity_threshold", {"k": 3}),
    )
    assert registry.build("tuned", "-").model == "severity-k7"
    assert registry.build("fixed", "-").model == "severity-k3"


@pytest.mark.parametrize("k", [-1, 17, True, "high", 2.5])
def test_severity_rejects_invalid_k(k: object) -> None:
    registry = _registry(StrategySpec("bad", "severity_threshold", {"k": k}))
    with pytest.raises(ConfigurationError):
        registry.build("bad", "-")


def test_severity_constructor_rejects_out_of_range_k() -> None:
    with pytest.raises(ConfigurationError):
        SeverityThresholdStrategy("sev", 99, _clock())


def test_tuned_k_missing_from_model_is_a_configuration_error() -> None:
    with pytest.raises(ConfigurationError, match="tuned severity k"):
        severity_k_from(_classifier(metadata={"feature_schema": SCHEMA.to_dict()}))


def _gbdt(score: float, alerts: Sequence[Alert] = (), **params: object) -> GbdtClassifierStrategy:
    spec = StrategySpec("gbdt", "gbdt_classifier", params)
    strategy = _registry(spec, deps=_deps(_classifier(score), alerts)).build("gbdt", "-")
    assert isinstance(strategy, GbdtClassifierStrategy)
    return strategy


def test_gbdt_escalates_at_or_above_threshold_and_logs_features() -> None:
    earlier = alert("a-0", at=T0 + timedelta(minutes=30))
    target = replace(alert("a-1"), severity_level=None)
    strategy = _gbdt(0.5, [earlier, target])
    context, ledger = _context()
    outcome = strategy.triage(target, context)
    assert outcome.decision is TriageDecision.ESCALATE
    assert outcome.score == 0.5
    assert strategy.model == "f" * 64
    data = ledger.entries[0].data
    assert data["score"] == 0.5
    assert data["threshold"] == 0.5
    assert data["model_hash"] == "f" * 64
    features = data["features"]
    assert isinstance(features, Mapping)
    assert features["related_alerts"] == 1.0
    assert features["level"] is None


def test_gbdt_dismisses_below_threshold_and_accepts_overrides() -> None:
    strategy = _gbdt(0.3, threshold=0.4, related_window_minutes=60)
    context, _ = _context()
    outcome = strategy.triage(alert(), context)
    assert outcome.decision is TriageDecision.DISMISS
    assert strategy.threshold == 0.4


def test_gbdt_forces_escalate_when_the_siem_fails() -> None:
    deps = replace(_deps(), alert_search=FailingAlertSearch(ExternalServiceError("down")))
    registry = _registry(StrategySpec("gbdt", "gbdt_classifier"), deps=deps)
    context, ledger = _context()
    outcome = registry.build("gbdt", "-").triage(alert(), context)
    assert outcome.decision is TriageDecision.ESCALATE
    assert outcome.forced
    assert "ExternalServiceError" in outcome.forced_reason
    assert outcome.forced_cause is ForcedCause.INFRASTRUCTURE
    assert ledger.entries[0].status == "forced"


@pytest.mark.parametrize(
    "params",
    [
        {"model": ""},
        {"model": 3},
        {"threshold": "high"},
        {"threshold": True},
        {"threshold": 1.5},
        {"related_window_minutes": 30},
        {"related_window_minutes": "60"},
    ],
)
def test_gbdt_rejects_invalid_params(params: dict[str, object]) -> None:
    registry = _registry(StrategySpec("gbdt", "gbdt_classifier", params))
    with pytest.raises(ConfigurationError):
        registry.build("gbdt", "-")


@pytest.mark.parametrize(
    "metadata",
    [
        {},
        {"feature_schema": {"version": "x"}},
        {"feature_schema": {**SCHEMA.to_dict(), "groups": [], "feature_names": None}},
    ],
)
def test_feature_schema_must_be_in_the_sidecar(metadata: dict[str, object]) -> None:
    with pytest.raises(IntegrityError):
        feature_schema_of(_classifier(metadata=metadata))


def test_feature_schema_must_match_model_features() -> None:
    other = FeatureSchema(rule_ids=(), hosts=(), groups=())
    model = FixedScoreClassifier(SCHEMA.feature_names, {"feature_schema": other.to_dict()})
    with pytest.raises(IntegrityError, match="differ"):
        feature_schema_of(model)


def test_classical_deps_default_timer_and_clock() -> None:
    deps = _deps()
    assert isinstance(deps.elapsed(), float)
    assert isinstance(deps.clock.now(), datetime)
    assert WEB.name == "web-1"
