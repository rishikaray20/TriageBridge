"""Use case: run a triage strategy over one dev alert or the frozen dev sample.

One run is one run id and one ledger. The service checks the frozen splits first and never
touches the test split in Phase 2: `sample` accepts only the dev split, and `one` looks the
alert up in dev scenarios only. Strategies record their own steps and decisions; the service
writes the `RUN_START` entry and, if a strategy raises (it should not), a forced ESCALATE
decision, because failures are data. No labels are read here, so the report has no accuracy.
"""

from __future__ import annotations

import random
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from statistics import fmean
from typing import Protocol

import structlog

from triagebench.domain.alert import Alert
from triagebench.domain.errors import ConfigurationError, IntegrityError, NotFoundError
from triagebench.domain.investigation import TimeHorizon
from triagebench.domain.ledger import EntryKind, LedgerEntry
from triagebench.domain.splits import SplitManifest, SplitName
from triagebench.domain.triage import ForcedCause, TriageDecision, TriageOutcome
from triagebench.ports.alerts import AlertSearch
from triagebench.ports.ledger import LedgerFactory
from triagebench.ports.strategy import RunContext, TriageStrategy
from triagebench.ports.system import ProgressSink

log = structlog.get_logger(component="triage-run")

STRATEGY_ERROR = "strategy_error"
"""`forced_reason` of the ESCALATE recorded when a strategy raises."""

type StrategyBuilder = Callable[[str, str], TriageStrategy]
"""Builds a strategy from its configured name and a model id (`StrategyRegistry.build`)."""


class SplitVerifier(Protocol):
    """Returns the frozen split manifest after checking it (`SplitGuard` satisfies this)."""

    def verify(self) -> SplitManifest:
        """Return the verified manifest; raise if the frozen splits changed."""
        ...


@dataclass(frozen=True, slots=True)
class RunEnvironment:
    """Per-service settings and sources of time and identity."""

    horizon: TimeHorizon
    clock: Callable[[], datetime]
    new_run_id: Callable[[], str]


@dataclass(frozen=True, slots=True)
class RunReport:
    """Outcomes of one run and the aggregates of the Phase 2 report (no accuracy)."""

    run_id: str
    strategy: str
    model: str
    ledger_location: str
    outcomes: tuple[TriageOutcome, ...]
    wall_seconds: float

    @property
    def decision_counts(self) -> Mapping[str, int]:
        """Number of alerts per decision (every decision listed, zero included)."""
        counts = Counter(str(outcome.decision) for outcome in self.outcomes)
        return {str(decision): counts[str(decision)] for decision in TriageDecision}

    @property
    def forced_count(self) -> int:
        """Alerts whose ESCALATE was forced by a rule rather than chosen by the model."""
        return sum(outcome.forced for outcome in self.outcomes)

    @property
    def forced_reasons(self) -> Mapping[str, int]:
        """Forced outcomes by reason."""
        return dict(Counter(o.forced_reason for o in self.outcomes if o.forced))

    @property
    def forced_causes(self) -> Mapping[str, int]:
        """Forced outcomes by cause (`infrastructure` marks model-server failures)."""
        return dict(Counter(str(o.forced_cause) for o in self.outcomes if o.forced_cause))

    @property
    def parse_failures(self) -> int:
        """Total model outputs that failed to parse."""
        return sum(outcome.parse_failures for outcome in self.outcomes)

    @property
    def mean_steps(self) -> float:
        """Average investigation steps per alert."""
        return _mean([outcome.steps for outcome in self.outcomes])

    @property
    def mean_prompt_tokens(self) -> float:
        """Average prompt tokens per alert."""
        return _mean([outcome.prompt_tokens for outcome in self.outcomes])

    @property
    def mean_completion_tokens(self) -> float:
        """Average completion tokens per alert."""
        return _mean([outcome.completion_tokens for outcome in self.outcomes])

    @property
    def mean_seconds_per_alert(self) -> float:
        """Average seconds per alert as reported by the strategy."""
        return _mean([outcome.seconds for outcome in self.outcomes])

    def summary(self) -> dict[str, object]:
        """JSON-compatible aggregates (for logs, the CLI and the Phase 2 report)."""
        return {
            "run_id": self.run_id,
            "strategy": self.strategy,
            "model": self.model,
            "ledger": self.ledger_location,
            "alerts": len(self.outcomes),
            "decisions": dict(self.decision_counts),
            "forced": self.forced_count,
            "forced_reasons": dict(self.forced_reasons),
            "forced_causes": dict(self.forced_causes),
            "parse_failures": self.parse_failures,
            "mean_steps": self.mean_steps,
            "mean_prompt_tokens": self.mean_prompt_tokens,
            "mean_completion_tokens": self.mean_completion_tokens,
            "mean_seconds_per_alert": self.mean_seconds_per_alert,
            "wall_seconds": self.wall_seconds,
        }


def _mean(values: Sequence[float]) -> float:
    return fmean(values) if values else 0.0


def sample_order(manifest: SplitManifest, n: int) -> tuple[str, ...]:
    """The first `n` dev-sample alert ids in the run order shared by every strategy.

    The order is a shuffle of the sorted ids seeded with `manifest.seed`, so every strategy
    and model sees the same alerts for the same `n`, and a larger `n` extends a smaller one.

    Raises:
        ConfigurationError: If `n` is not in 1..len(dev sample).
    """
    ids = sorted(manifest.dev_sample_alert_ids)
    if not 1 <= n <= len(ids):
        msg = f"n must be between 1 and {len(ids)} (the frozen dev sample), got {n}"
        raise ConfigurationError(msg)
    random.Random(manifest.seed).shuffle(ids)  # noqa: S311 - reproducible order, not crypto
    return tuple(ids[:n])


@dataclass(frozen=True, slots=True)
class _Plan:
    """What one run triages and how it was selected (recorded in `RUN_START`)."""

    alerts: tuple[Alert, ...]
    manifest: SplitManifest
    mode: str


class TriageRunService:
    """Runs a strategy over dev alerts, one ledger per run (`tb triage one|sample`)."""

    def __init__(
        self,
        strategies: StrategyBuilder,
        alerts: AlertSearch,
        splits: SplitVerifier,
        ledgers: LedgerFactory,
        environment: RunEnvironment,
    ) -> None:
        """Wire the strategy builder, alert lookup, split guard, ledgers and environment."""
        self._strategies = strategies
        self._alerts = alerts
        self._splits = splits
        self._ledgers = ledgers
        self._env = environment

    def one(
        self, alert_id: str, strategy: str, model: str, progress: ProgressSink | None = None
    ) -> RunReport:
        """Triage one alert of a dev scenario.

        Raises:
            SplitChangedError: (from the split guard) If the frozen splits changed.
            NotFoundError: If no dev scenario has the alert (test alerts are refused).
            ConfigurationError: If the strategy is unknown or the run id is unsafe.
        """
        manifest = self._splits.verify()
        alert = self._locate(manifest, alert_id)
        return self._run(strategy, model, _Plan((alert,), manifest, "one"), progress)

    def sample(
        self,
        split: SplitName,
        n: int,
        strategy: str,
        model: str,
        progress: ProgressSink | None = None,
    ) -> RunReport:
        """Triage the first `n` alerts of the frozen dev sample (see `sample_order`).

        Raises:
            ConfigurationError: If `split` is not dev, or `n` is out of range.
            SplitChangedError: (from the split guard) If the frozen splits changed.
        """
        if split is not SplitName.DEV:
            msg = f"Phase 2 runs use the dev split only; the {split} split is never touched"
            raise ConfigurationError(msg)
        manifest = self._splits.verify()
        scenario = manifest.dev_sample_scenario
        ids = sample_order(manifest, n)
        alerts = tuple(self._alerts.get_alert(scenario, alert_id) for alert_id in ids)
        return self._run(strategy, model, _Plan(alerts, manifest, "sample"), progress)

    def _locate(self, manifest: SplitManifest, alert_id: str) -> Alert:
        first = manifest.dev_sample_scenario
        scenarios = [first, *sorted(set(manifest.dev_scenarios) - {first})]
        for scenario in scenarios:
            try:
                alert = self._alerts.get_alert(scenario, alert_id)
            except NotFoundError:
                continue
            if manifest.split_of(alert.scenario_id) is not SplitName.DEV:
                msg = f"alert {alert_id} came back from non-dev scenario {alert.scenario_id}"
                raise IntegrityError(msg)
            return alert
        msg = (
            f"alert {alert_id} is not in any dev scenario {scenarios}; "
            "test-split alerts are refused in Phase 2"
        )
        raise NotFoundError(msg)

    def _run(self, name: str, model: str, plan: _Plan, progress: ProgressSink | None) -> RunReport:
        strategy = self._strategies(name, model)
        run_id = self._env.new_run_id()
        ledger = self._ledgers.open(run_id)
        bound = log.bind(run_id=run_id, strategy=strategy.name, model=strategy.model)
        started = self._env.clock()
        ledger.append(_start_entry(run_id, strategy, plan, self._env.horizon, started))
        bound.info("run_started", mode=plan.mode, alerts=len(plan.alerts), ledger=ledger.location)
        context = RunContext(run_id, ledger, self._env.horizon)
        outcomes: list[TriageOutcome] = []
        for done, alert in enumerate(plan.alerts, start=1):
            outcomes.append(self._triage(strategy, alert, context))
            bound.info("alert_triaged", **_outcome_fields(outcomes[-1]))
            if progress is not None:
                progress.update(f"triage {strategy.name}", done, len(plan.alerts))
        wall = (self._env.clock() - started).total_seconds()
        report = RunReport(
            run_id, strategy.name, strategy.model, ledger.location, tuple(outcomes), wall
        )
        bound.info("run_finished", **report.summary())
        return report

    def _triage(self, strategy: TriageStrategy, alert: Alert, context: RunContext) -> TriageOutcome:
        started = self._env.clock()
        try:
            return strategy.triage(alert, context)
        except Exception as error:  # failures are data: log, record a forced escalate, go on
            finished = self._env.clock()
            log.exception("strategy_raised", run_id=context.run_id, alert_id=alert.id)
            return _forced_escalate(strategy, alert, context, error, (started, finished))


def _start_entry(
    run_id: str, strategy: TriageStrategy, plan: _Plan, horizon: TimeHorizon, at: datetime
) -> LedgerEntry:
    manifest = plan.manifest
    alert_ids = [alert.id for alert in plan.alerts]
    return LedgerEntry(
        run_id=run_id,
        alert_id="",
        strategy=strategy.name,
        model=strategy.model,
        prompt_template_version="",
        step=0,
        kind=EntryKind.RUN_START,
        timestamp=at,
        summary=f"{plan.mode}: {len(alert_ids)} dev alert(s)",
        data={
            "mode": plan.mode,
            "split": str(SplitName.DEV),
            "n": len(alert_ids),
            "alert_ids": alert_ids,
            "scenarios": sorted({alert.scenario_id for alert in plan.alerts}),
            "split_hash": manifest.content_hash(),
            "seed": manifest.seed,
            "horizon": {
                "look_back_seconds": horizon.look_back.total_seconds(),
                "look_ahead_seconds": horizon.look_ahead.total_seconds(),
            },
        },
    )


def _forced_escalate(
    strategy: TriageStrategy,
    alert: Alert,
    context: RunContext,
    error: Exception,
    span: tuple[datetime, datetime],
) -> TriageOutcome:
    detail = f"{type(error).__name__}: {error}"
    rationale = f"strategy raised an unexpected error; escalated for analyst review ({detail})"
    seconds = max((span[1] - span[0]).total_seconds(), 0.0)
    context.ledger.append(
        LedgerEntry(
            run_id=context.run_id,
            alert_id=alert.id,
            strategy=strategy.name,
            model=strategy.model,
            prompt_template_version="",
            step=0,
            kind=EntryKind.DECISION,
            timestamp=span[1],
            latency_seconds=seconds,
            decision=str(TriageDecision.ESCALATE),
            rationale=rationale,
            data={
                "error": detail,
                "forced": True,
                "forced_reason": STRATEGY_ERROR,
                "forced_cause": str(ForcedCause.INTERNAL),
            },
        )
    )
    return TriageOutcome(
        alert_id=alert.id,
        decision=TriageDecision.ESCALATE,
        evidence=(),
        rationale=rationale,
        strategy=strategy.name,
        model=strategy.model,
        run_id=context.run_id,
        seconds=seconds,
        forced=True,
        forced_reason=STRATEGY_ERROR,
        forced_cause=ForcedCause.INTERNAL,
    )


def _outcome_fields(outcome: TriageOutcome) -> dict[str, object]:
    return {
        "alert_id": outcome.alert_id,
        "decision": str(outcome.decision),
        "forced": outcome.forced,
        "forced_reason": outcome.forced_reason,
        "forced_cause": str(outcome.forced_cause) if outcome.forced_cause else None,
        "steps": outcome.steps,
        "seconds": outcome.seconds,
    }
