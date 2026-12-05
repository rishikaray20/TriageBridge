"""The three classical baselines. Each writes one DECISION ledger entry per alert."""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime

from triagebench.application.baselines.features import FeatureSchema, count_related
from triagebench.domain.alert import Alert
from triagebench.domain.errors import ConfigurationError, ExternalServiceError, TriageBenchError
from triagebench.domain.ledger import EntryKind, LedgerEntry
from triagebench.domain.triage import ForcedCause, TriageDecision, TriageOutcome
from triagebench.ports.alerts import AlertSearch
from triagebench.ports.classifier import AlertClassifier
from triagebench.ports.strategy import RunContext

NO_PROMPT = "none"
"""`prompt_template_version` of classical baselines, which use no prompt."""

MAX_SEVERITY_K = 16
"""k = 16 dismisses every alert that has a level (Wazuh levels are 0-15)."""


@dataclass(frozen=True, slots=True)
class Clock:
    """Wall clock for ledger timestamps and a monotonic timer for latencies."""

    now: Callable[[], datetime]
    elapsed: Callable[[], float]


@dataclass(frozen=True, slots=True)
class _Verdict:
    decision: TriageDecision
    rationale: str
    data: Mapping[str, object] = field(default_factory=dict)
    score: float | None = None
    forced_reason: str = ""
    forced_cause: ForcedCause = ForcedCause.INTERNAL


@dataclass(frozen=True, slots=True)
class _Identity:
    name: str
    model: str
    clock: Clock


def _finish(
    identity: _Identity, alert: Alert, context: RunContext, verdict: _Verdict, started: float
) -> TriageOutcome:
    """Record the DECISION entry and build the outcome."""
    seconds = max(0.0, identity.clock.elapsed() - started)
    context.ledger.append(
        LedgerEntry(
            run_id=context.run_id,
            alert_id=alert.id,
            strategy=identity.name,
            model=identity.model,
            prompt_template_version=NO_PROMPT,
            step=0,
            kind=EntryKind.DECISION,
            timestamp=identity.clock.now(),
            status="forced" if verdict.forced_reason else "ok",
            latency_seconds=seconds,
            decision=str(verdict.decision),
            rationale=verdict.rationale,
            data={
                **verdict.data,
                "forced_reason": verdict.forced_reason,
                "forced_cause": str(verdict.forced_cause) if verdict.forced_reason else None,
            },
        )
    )
    return TriageOutcome(
        alert_id=alert.id,
        decision=verdict.decision,
        evidence=(),
        rationale=verdict.rationale,
        strategy=identity.name,
        model=identity.model,
        run_id=context.run_id,
        steps=0,
        seconds=seconds,
        forced=bool(verdict.forced_reason),
        forced_reason=verdict.forced_reason,
        forced_cause=verdict.forced_cause if verdict.forced_reason else None,
        score=verdict.score,
    )


class EscalateAllStrategy:
    """Escalates every alert: perfect attack recall, no workload reduction (lower bound)."""

    def __init__(self, name: str, clock: Clock) -> None:
        """Configure the strategy name and clocks."""
        self._identity = _Identity(name, "none", clock)

    @property
    def name(self) -> str:
        """Configured strategy name."""
        return self._identity.name

    @property
    def model(self) -> str:
        """No model: `none`."""
        return self._identity.model

    def triage(self, alert: Alert, context: RunContext) -> TriageOutcome:
        """ESCALATE."""
        started = self._identity.clock.elapsed()
        verdict = _Verdict(
            TriageDecision.ESCALATE, "escalate_all baseline escalates every alert", {"rule": "all"}
        )
        return _finish(self._identity, alert, context, verdict, started)


class SeverityThresholdStrategy:
    """Escalates alerts whose Wazuh rule level is at least `k`; alerts without one escalate."""

    def __init__(self, name: str, k: int, clock: Clock) -> None:
        """Configure the name, the level threshold `k` (0-16) and clocks.

        Raises:
            ConfigurationError: If `k` is outside 0-16.
        """
        if not 0 <= k <= MAX_SEVERITY_K:
            msg = f"severity k must be in 0..{MAX_SEVERITY_K}, got {k}"
            raise ConfigurationError(msg)
        self._k = k
        self._identity = _Identity(name, f"severity-k{k}", clock)

    @property
    def name(self) -> str:
        """Configured strategy name."""
        return self._identity.name

    @property
    def model(self) -> str:
        """`severity-k<k>`."""
        return self._identity.model

    @property
    def k(self) -> int:
        """The level threshold."""
        return self._k

    def triage(self, alert: Alert, context: RunContext) -> TriageOutcome:
        """ESCALATE if level >= k or the level is missing, else DISMISS."""
        started = self._identity.clock.elapsed()
        level = alert.severity_level
        data: dict[str, object] = {"k": self._k, "severity_level": level}
        if level is None:
            verdict = _Verdict(TriageDecision.ESCALATE, "alert has no rule level", data)
        elif level >= self._k:
            verdict = _Verdict(TriageDecision.ESCALATE, f"rule level {level} >= k={self._k}", data)
        else:
            verdict = _Verdict(TriageDecision.DISMISS, f"rule level {level} < k={self._k}", data)
        return _finish(self._identity, alert, context, verdict, started)


class GbdtClassifierStrategy:
    """Scores alert features with a trained LightGBM model; escalates if score >= threshold.

    The related-alert count is the only SIEM query. If the query or the model fails, the
    alert is escalated (forced) and the failure is recorded.
    """

    def __init__(
        self,
        name: str,
        classifier: AlertClassifier,
        schema: FeatureSchema,
        search: AlertSearch,
        clock: Clock,
        threshold: float | None = None,
    ) -> None:
        """Configure the model, its feature schema, the SIEM search and the threshold.

        Raises:
            ConfigurationError: If the threshold is outside [0, 1].
        """
        info = classifier.info
        self._threshold = info.threshold if threshold is None else threshold
        if not 0.0 <= self._threshold <= 1.0:
            msg = f"threshold must be in [0, 1], got {self._threshold}"
            raise ConfigurationError(msg)
        self._classifier = classifier
        self._schema = schema
        self._search = search
        self._identity = _Identity(name, info.model_hash, clock)

    @property
    def name(self) -> str:
        """Configured strategy name."""
        return self._identity.name

    @property
    def model(self) -> str:
        """SHA-256 of the model file and its sidecar."""
        return self._identity.model

    @property
    def threshold(self) -> float:
        """Decision threshold on the escalate probability."""
        return self._threshold

    def triage(self, alert: Alert, context: RunContext) -> TriageOutcome:
        """Score the alert and decide; failures force an ESCALATE."""
        started = self._identity.clock.elapsed()
        window_minutes = self._schema.related_window.total_seconds() / 60
        base: dict[str, object] = {
            "model_hash": self.model,
            "threshold": self._threshold,
            "related_window_minutes": window_minutes,
        }
        try:
            verdict = self._score(alert, base)
        except TriageBenchError as exc:
            reason = f"gbdt scoring failed: {type(exc).__name__}: {exc}"
            cause = (
                ForcedCause.INFRASTRUCTURE
                if isinstance(exc, ExternalServiceError)
                else ForcedCause.INTERNAL
            )
            verdict = _Verdict(
                TriageDecision.ESCALATE, reason, base, forced_reason=reason, forced_cause=cause
            )
        return _finish(self._identity, alert, context, verdict, started)

    def _score(self, alert: Alert, base: Mapping[str, object]) -> _Verdict:
        related = count_related(self._search, alert, self._schema.related_window)
        row = self._schema.encode(alert, related)
        score = min(1.0, max(0.0, float(self._classifier.predict_proba([row])[0])))
        escalate = score >= self._threshold
        decision = TriageDecision.ESCALATE if escalate else TriageDecision.DISMISS
        relation = ">=" if escalate else "<"
        data = {
            **base,
            "score": score,
            "inputs": {
                "rule_id": alert.rule_id,
                "host": alert.host.name,
                "level": alert.severity_level,
                "rule_groups": list(alert.rule_groups),
                "related_alerts": related,
            },
            "features": {
                name: None if math.isnan(value) else value
                for name, value in zip(self._schema.feature_names, row, strict=True)
            },
        }
        rationale = f"classifier score {score:.4f} {relation} threshold {self._threshold:.4f}"
        return _Verdict(decision, rationale, data, score=score)
