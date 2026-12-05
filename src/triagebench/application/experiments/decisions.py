"""Per-pair work of the experiment runner: triage one alert, turn the outcome into a record.

`triage_pair` runs on a worker thread; it never raises for strategy failures (they become a
forced ESCALATE with cause `internal`, like `application.runs`) or for an unreachable alert
store (a forced ESCALATE with cause `infrastructure`, so the pair is re-run later).
`to_record` runs on the calling thread, which is the only writer of the results store.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime

import structlog

from triagebench.application.experiments.plan import PendingPair
from triagebench.application.experiments.tally import LedgerTally, TallyingLedger
from triagebench.application.runs import STRATEGY_ERROR
from triagebench.domain.errors import ExternalServiceError
from triagebench.domain.experiment import DecisionRecord
from triagebench.domain.ledger import EntryKind, LedgerEntry
from triagebench.domain.triage import ForcedCause, TriageDecision, TriageOutcome
from triagebench.ports.alerts import AlertSearch
from triagebench.ports.strategy import RunContext, TriageStrategy

log = structlog.get_logger(component="experiment-runner")

ALERT_LOOKUP_FAILED = "alert_lookup_failed"
"""`forced_reason` when the alert could not be read from the SIEM (retryable)."""


@dataclass(frozen=True, slots=True)
class ConfigRun:
    """One config's collaborators within one runner invocation (one ledger, one run id)."""

    strategy: TriageStrategy
    ledger: TallyingLedger
    context: RunContext

    @property
    def run_id(self) -> str:
        """The run id of this config's ledger."""
        return self.context.run_id


@dataclass(frozen=True, slots=True)
class PairResult:
    """What a worker hands back to the calling thread."""

    pair: PendingPair
    run: ConfigRun
    outcome: TriageOutcome
    tally: LedgerTally


@dataclass(frozen=True, slots=True)
class _Failure:
    """A failure that ends in a forced ESCALATE."""

    error: Exception
    cause: ForcedCause
    reason: str
    span: tuple[datetime, datetime]


def triage_pair(
    pair: PendingPair, run: ConfigRun, alerts: AlertSearch, clock: Callable[[], datetime]
) -> PairResult:
    """Look the alert up and triage it; failures become forced ESCALATEs.

    Raises:
        TriageBenchError: Only for alert-lookup errors other than `ExternalServiceError`
            (for example `NotFoundError`: the frozen alert list and the SIEM disagree).
    """
    started = clock()
    try:
        alert = alerts.get_alert(pair.scenario_id, pair.alert_id)
    except ExternalServiceError as error:
        log.warning("alert_lookup_failed", run_id=run.run_id, alert_id=pair.alert_id)
        failure = _Failure(
            error, ForcedCause.INFRASTRUCTURE, ALERT_LOOKUP_FAILED, (started, clock())
        )
        outcome = _forced_escalate(run, pair.alert_id, failure)
    else:
        try:
            outcome = run.strategy.triage(alert, run.context)
        except Exception as error:  # failures are data: record a forced escalate, go on
            log.exception("strategy_raised", run_id=run.run_id, alert_id=pair.alert_id)
            failure = _Failure(error, ForcedCause.INTERNAL, STRATEGY_ERROR, (started, clock()))
            outcome = _forced_escalate(run, pair.alert_id, failure)
    return PairResult(pair, run, outcome, run.ledger.take(pair.alert_id))


def _forced_escalate(run: ConfigRun, alert_id: str, failure: _Failure) -> TriageOutcome:
    detail = f"{type(failure.error).__name__}: {failure.error}"
    rationale = f"triage failed unexpectedly; escalated for analyst review ({detail})"
    seconds = max((failure.span[1] - failure.span[0]).total_seconds(), 0.0)
    data: Mapping[str, object] = {
        "error": detail,
        "forced": True,
        "forced_reason": failure.reason,
        "forced_cause": str(failure.cause),
    }
    run.ledger.append(
        LedgerEntry(
            run_id=run.run_id,
            alert_id=alert_id,
            strategy=run.strategy.name,
            model=run.strategy.model,
            prompt_template_version="",
            step=0,
            kind=EntryKind.DECISION,
            timestamp=failure.span[1],
            latency_seconds=seconds,
            decision=str(TriageDecision.ESCALATE),
            rationale=rationale,
            data=data,
        )
    )
    return TriageOutcome(
        alert_id=alert_id,
        decision=TriageDecision.ESCALATE,
        evidence=(),
        rationale=rationale,
        strategy=run.strategy.name,
        model=run.strategy.model,
        run_id=run.run_id,
        seconds=seconds,
        forced=True,
        forced_reason=failure.reason,
        forced_cause=failure.cause,
    )


def to_record(
    result: PairResult, experiment_id: str, completed_at: datetime, *, post_hoc: bool = False
) -> DecisionRecord:
    """The results-store row of one finished pair (`post_hoc`: see ADR 0019)."""
    config, outcome, tally = result.pair.config, result.outcome, result.tally
    return DecisionRecord(
        experiment_id=experiment_id,
        config_id=config.config_id,
        config_label=config.label,
        alert_id=result.pair.alert_id,
        scenario_id=result.pair.scenario_id,
        strategy=config.strategy,
        model=config.model,
        seed=config.seed,
        decision=outcome.decision,
        completed_at=completed_at,
        temperature=config.temperature,
        forced=outcome.forced,
        forced_cause=outcome.forced_cause,
        gate_triggered=tally.gate_triggered,
        steps=outcome.steps,
        tool_calls=tally.tool_calls,
        tool_errors=tally.tool_errors,
        argument_repairs=tally.argument_repairs,
        prompt_tokens=outcome.prompt_tokens,
        completion_tokens=outcome.completion_tokens,
        seconds=outcome.seconds,
        parse_failures=outcome.parse_failures,
        score=outcome.score,
        run_id=result.run.run_id,
        ledger_path=result.run.ledger.location,
        attempt=result.pair.attempt,
        post_hoc=post_hoc,
    )
