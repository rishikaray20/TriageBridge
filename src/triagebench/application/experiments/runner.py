"""Use case: run an experiment's pending (config, alert) pairs, resumably (ADR 0018, 0019).

One invocation captures the environment once, opens one ledger per config (run id
`<invocation>-<config_id>`, starting with a `RUN_START` entry), and triages the pending
pairs in plan order on a bounded worker pool. Only the calling thread writes to the results
store. Ctrl-C stops scheduling and lets in-flight decisions finish (a second Ctrl-C abandons
them; they stay pending); the report says the run was interrupted. Test-sample experiments
need a `TestRunPermission` whose lock still matches the captured environment.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import dataclass
from datetime import datetime

import structlog

from triagebench.application.experiments.decisions import (
    ConfigRun,
    PairResult,
    to_record,
    triage_pair,
)
from triagebench.application.experiments.lock import TestRunPermission
from triagebench.application.experiments.plan import WorkPlan, plan_work
from triagebench.application.experiments.spec import Experiment
from triagebench.application.experiments.tally import TallyingLedger
from triagebench.application.runs import RunEnvironment
from triagebench.domain.errors import ConfigurationError, IntegrityError
from triagebench.domain.experiment import (
    AlertSet,
    DecisionRecord,
    EnvironmentCapture,
    RunConfig,
)
from triagebench.domain.ledger import EntryKind, LedgerEntry
from triagebench.ports.alerts import AlertSearch
from triagebench.ports.experiments import (
    AlertSetSource,
    EnvironmentProbe,
    ResultsStore,
    StrategyBuilder,
)
from triagebench.ports.ledger import LedgerFactory
from triagebench.ports.strategy import RunContext

log = structlog.get_logger(component="experiment-runner")

_POLL_SECONDS = 0.5  # timed waits keep the calling thread responsive to Ctrl-C


@dataclass(frozen=True, slots=True)
class ExperimentPorts:
    """The ports the runner depends on."""

    strategies: StrategyBuilder
    alerts: AlertSearch
    alert_sets: AlertSetSource
    results: ResultsStore
    ledgers: LedgerFactory
    probe: EnvironmentProbe


@dataclass(frozen=True, slots=True)
class ProgressEvent:
    """One finished pair: counts for this invocation and an ETA from its mean pace."""

    done: int
    total: int
    config_label: str
    model: str
    alert_id: str
    decision: str
    elapsed_seconds: float
    eta_seconds: float


type ProgressCallback = Callable[[ProgressEvent], None]
"""Receives a `ProgressEvent` on the calling thread after every recorded pair."""


@dataclass(frozen=True, slots=True)
class RunOptions:
    """How to run: worker count, test permission and a progress callback."""

    workers: int = 1
    permission: TestRunPermission | None = None
    progress: ProgressCallback | None = None


@dataclass(frozen=True, slots=True)
class ExperimentReport:
    """What one invocation did."""

    experiment_id: str
    invocation_id: str
    total_pairs: int
    already_complete: int
    planned: int
    records: tuple[DecisionRecord, ...]
    ledgers: Mapping[str, str]
    wall_seconds: float
    interrupted: bool = False
    abandoned: int = 0
    post_hoc: bool = False

    @property
    def remaining(self) -> int:
        """Pairs still pending after this invocation."""
        return self.planned - len(self.records)

    def summary(self) -> dict[str, object]:
        """JSON-compatible summary for logs and the CLI."""
        return {
            "experiment_id": self.experiment_id,
            "invocation_id": self.invocation_id,
            "total_pairs": self.total_pairs,
            "already_complete": self.already_complete,
            "planned": self.planned,
            "recorded": len(self.records),
            "remaining": self.remaining,
            "interrupted": self.interrupted,
            "abandoned": self.abandoned,
            "post_hoc": self.post_hoc,
            "ledgers": dict(self.ledgers),
            "wall_seconds": self.wall_seconds,
        }


class ExperimentRunner:
    """Runs experiments resumably and records one `DecisionRecord` per attempt."""

    def __init__(self, ports: ExperimentPorts, environment: RunEnvironment) -> None:
        """Wire the ports and the horizon, clock and run-id source."""
        self._ports = ports
        self._env = environment

    def run(self, experiment: Experiment, options: RunOptions | None = None) -> ExperimentReport:
        """Run every pending pair of `experiment`.

        Raises:
            ConfigurationError: If a test-sample experiment has no matching permission, a
                config sets a temperature, workers < 1, or a strategy cannot be built.
            IntegrityError: If the environment no longer matches the test lock.
            NotFoundError: If the alert set is not frozen or an alert is missing.
        """
        options = options or RunOptions()
        _check(experiment, options)
        started = self._env.clock()
        records = self._ports.results.records(experiment.experiment_id)
        plan = plan_work(experiment, self._ports.alert_sets, records)
        invocation = self._env.new_run_id()
        if not plan.pending:
            return _report(plan, invocation, None, options, 0.0)
        capture = self._ports.probe.capture(experiment.models_used())
        _check_lock(plan, capture, options.permission)
        self._ports.results.save_environment(experiment.experiment_id, invocation, capture)
        log.info("experiment_started", run_id=invocation, **_plan_fields(plan))
        execution = self._execute(experiment, plan, invocation, options)
        wall = (self._env.clock() - started).total_seconds()
        report = _report(plan, invocation, execution, options, wall)
        log.info("experiment_finished", run_id=invocation, **report.summary())
        return report

    def _execute(
        self, experiment: Experiment, plan: WorkPlan, invocation: str, options: RunOptions
    ) -> _Execution:
        start = _RunStart(invocation, plan, experiment.alert_set, _post_hoc(options))
        execution = _Execution(
            _Invocation(
                experiment,
                plan,
                invocation,
                options,
                lambda config: self._open(experiment, config, start),
                self._ports.alerts,
                self._ports.results,
                self._env.clock,
            )
        )
        execution.start()
        return execution

    def _open(self, experiment: Experiment, config: RunConfig, start: _RunStart) -> ConfigRun:
        strategy = self._ports.strategies.build(config, experiment.flags)
        run_id = f"{start.invocation}-{config.config_id}"
        ledger = TallyingLedger(self._ports.ledgers.open(run_id))
        run = ConfigRun(strategy, ledger, RunContext(run_id, ledger, self._env.horizon))
        ledger.append(_start_entry(run, experiment, config, start, self._env.clock()))
        return run


def _check(experiment: Experiment, options: RunOptions) -> None:
    if options.workers < 1:
        msg = f"workers must be >= 1, got {options.workers}"
        raise ConfigurationError(msg)
    if experiment.alert_set is not AlertSet.TEST_SAMPLE:
        return
    permission = options.permission
    if permission is None or permission.experiment_id != experiment.experiment_id:
        msg = (
            f"experiment {experiment.name} runs on the test sample: it needs a test-run "
            "permission for this experiment (--confirm-test, ADR 0019)"
        )
        raise ConfigurationError(msg)


def _check_lock(
    plan: WorkPlan, capture: EnvironmentCapture, permission: TestRunPermission | None
) -> None:
    if permission is None or permission.post_hoc:
        return
    lock = permission.lock
    if (capture.reproducibility_key(), plan.alert_set_hash) != (
        lock.reproducibility_key,
        lock.alert_set_hash,
    ):
        msg = "the environment changed since the test-run permission was granted"
        raise IntegrityError(msg)


@dataclass(frozen=True, slots=True)
class _RunStart:
    """Invocation facts recorded in every config's `RUN_START` entry."""

    invocation: str
    plan: WorkPlan
    alert_set: AlertSet
    post_hoc: bool


def _start_entry(
    run: ConfigRun, experiment: Experiment, config: RunConfig, start: _RunStart, at: datetime
) -> LedgerEntry:
    mine = [pair for pair in start.plan.pending if pair.config == config]
    horizon = run.context.horizon
    return LedgerEntry(
        run_id=run.run_id,
        alert_id="",
        strategy=run.strategy.name,
        model=run.strategy.model,
        prompt_template_version="",
        step=0,
        kind=EntryKind.RUN_START,
        timestamp=at,
        summary=f"experiment {experiment.name}: {len(mine)} pair(s) of {config.label}",
        data={
            "mode": "experiment",
            "experiment_id": experiment.experiment_id,
            "experiment": experiment.name,
            "invocation_id": start.invocation,
            "config_id": config.config_id,
            "config": config.to_canonical_dict(),
            "flags": dict(experiment.flags),
            "alert_set": str(start.alert_set),
            "alert_set_hash": start.plan.alert_set_hash,
            "limit": experiment.limit,
            "n": len(mine),
            "alert_ids": [pair.alert_id for pair in mine],
            "attempts": {pair.alert_id: pair.attempt for pair in mine if pair.attempt > 1},
            "scenarios": sorted({pair.scenario_id for pair in mine}),
            "post_hoc": start.post_hoc,
            "horizon": {
                "look_back_seconds": horizon.look_back.total_seconds(),
                "look_ahead_seconds": horizon.look_ahead.total_seconds(),
            },
        },
    )


@dataclass(frozen=True, slots=True)
class _Invocation:
    """Everything one invocation's scheduling loop needs."""

    experiment: Experiment
    plan: WorkPlan
    run_id: str
    options: RunOptions
    open_run: Callable[[RunConfig], ConfigRun]
    alerts: AlertSearch
    results: ResultsStore
    clock: Callable[[], datetime]


class _Execution:
    """The mutable state of one invocation's scheduling loop (calling thread only)."""

    def __init__(self, invocation: _Invocation) -> None:
        """Start with nothing scheduled."""
        self._inv = invocation
        self.records: list[DecisionRecord] = []
        self.runs: dict[str, ConfigRun] = {}
        self.interrupted = False
        self.abandoned = 0
        self._in_flight: set[Future[PairResult]] = set()
        self._started = invocation.clock()

    def start(self) -> None:
        """Schedule every pending pair; on Ctrl-C drain in-flight work (twice: abandon)."""
        pool = ThreadPoolExecutor(self._inv.options.workers, thread_name_prefix="triage")
        try:
            self._schedule(pool)
            self._drain()
        except KeyboardInterrupt:
            self.interrupted = True
            in_flight = len(self._in_flight)
            log.warning("experiment_interrupted", run_id=self._inv.run_id, in_flight=in_flight)
            self._drain_after_interrupt()
        finally:
            pool.shutdown(wait=not self.abandoned, cancel_futures=True)

    def _schedule(self, pool: ThreadPoolExecutor) -> None:
        inv = self._inv
        for pair in inv.plan.pending:
            while len(self._in_flight) >= inv.options.workers:
                self._collect()
            run = self._run_for(pair.config)
            self._in_flight.add(pool.submit(triage_pair, pair, run, inv.alerts, inv.clock))

    def _run_for(self, config: RunConfig) -> ConfigRun:
        run = self.runs.get(config.config_id)
        if run is None:
            run = self.runs[config.config_id] = self._inv.open_run(config)
        return run

    def _drain(self) -> None:
        while self._in_flight:
            self._collect()

    def _drain_after_interrupt(self) -> None:
        try:
            self._drain()
        except KeyboardInterrupt:
            self.abandoned = len(self._in_flight)
            log.warning("in_flight_abandoned", run_id=self._inv.run_id, abandoned=self.abandoned)

    def _collect(self) -> None:
        done, _ = wait(self._in_flight, timeout=_POLL_SECONDS, return_when=FIRST_COMPLETED)
        for future in done:
            self._in_flight.discard(future)
            self._record(future.result())

    def _record(self, result: PairResult) -> None:
        inv = self._inv
        record = to_record(
            result, inv.experiment.experiment_id, inv.clock(), post_hoc=_post_hoc(inv.options)
        )
        inv.results.append(record)
        self.records.append(record)
        self._report_progress(record)

    def _report_progress(self, record: DecisionRecord) -> None:
        total, done = len(self._inv.plan.pending), len(self.records)
        elapsed = (self._inv.clock() - self._started).total_seconds()
        eta = elapsed / done * (total - done)
        log.info("pair_recorded", run_id=record.run_id, alert_id=record.alert_id, done=done)
        progress = self._inv.options.progress
        if progress is not None:
            label, model, alert_id = record.config_label, record.model, record.alert_id
            decision = str(record.decision)
            progress(ProgressEvent(done, total, label, model, alert_id, decision, elapsed, eta))


def _report(
    plan: WorkPlan, invocation: str, execution: _Execution | None, options: RunOptions, wall: float
) -> ExperimentReport:
    records = tuple(execution.records) if execution else ()
    runs = execution.runs if execution else {}
    return ExperimentReport(
        experiment_id=plan.experiment_id,
        invocation_id=invocation,
        total_pairs=plan.total_pairs,
        already_complete=plan.complete_pairs,
        planned=len(plan.pending),
        records=records,
        ledgers={cid: run.ledger.location for cid, run in runs.items()},
        wall_seconds=wall,
        interrupted=bool(execution and execution.interrupted),
        abandoned=execution.abandoned if execution else 0,
        post_hoc=_post_hoc(options),
    )


def _post_hoc(options: RunOptions) -> bool:
    return bool(options.permission and options.permission.post_hoc)


def _plan_fields(plan: WorkPlan) -> dict[str, object]:
    return {
        "experiment_id": plan.experiment_id,
        "total_pairs": plan.total_pairs,
        "pending": len(plan.pending),
        "alert_set_hash": plan.alert_set_hash,
    }
