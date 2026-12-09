"""Fakes for Phase 3 experiment tests: results store, probe, alert sets, strategies, locks."""

from __future__ import annotations

import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta

from tests.builders import T0, alert
from triagebench.application.experiments.lock import TestLock
from triagebench.application.experiments.spec import Experiment, ExperimentConfig
from triagebench.domain.alert import Alert
from triagebench.domain.errors import (
    ConfigurationError,
    ExternalServiceError,
    IntegrityError,
    NotFoundError,
)
from triagebench.domain.experiment import (
    AlertSet,
    DecisionRecord,
    EnvironmentCapture,
    RunConfig,
    canonical_hash,
)
from triagebench.domain.ledger import EntryKind, LedgerEntry
from triagebench.domain.time import TimeWindow
from triagebench.domain.triage import ForcedCause, TriageDecision, TriageOutcome
from triagebench.ports.alerts import AlertSearchResult
from triagebench.ports.strategy import RunContext

CAPTURE = EnvironmentCapture(
    captured_at=T0,
    git_sha="a" * 40,
    git_dirty=False,
    uv_lock_sha256="b" * 64,
    split_hash="c" * 64,
    model_digests={"m1": "sha256:1"},
    prompt_templates={"react/system@v2": "d" * 64},
    config_hashes={"strategies.yaml": "e" * 64},
    python="3.12.10",
    platform="test",
    hardware="none",
)


class InMemoryResultsStore:
    """`ResultsStore` over lists (it honours the results-store contract suite)."""

    def __init__(self) -> None:
        """Start empty."""
        self.rows: list[DecisionRecord] = []
        self.captures: list[tuple[str, str, EnvironmentCapture]] = []

    def append(self, record: DecisionRecord) -> None:
        """Store a record; a repeated (key, attempt) is refused like the real store."""
        if any(r.key == record.key and r.attempt == record.attempt for r in self.rows):
            raise IntegrityError(f"duplicate attempt {record.key} #{record.attempt}")
        self.rows.append(record)

    def records(self, experiment_id: str) -> tuple[DecisionRecord, ...]:
        """Records of one experiment in insertion order."""
        return tuple(r for r in self.rows if r.experiment_id == experiment_id)

    def experiments(self) -> tuple[str, ...]:
        """Sorted ids with a record or capture."""
        ids = {r.experiment_id for r in self.rows} | {c[0] for c in self.captures}
        return tuple(sorted(ids))

    def save_environment(
        self, experiment_id: str, run_id: str, capture: EnvironmentCapture
    ) -> None:
        """Store a capture."""
        self.captures.append((experiment_id, run_id, capture))

    def environments(self, experiment_id: str) -> tuple[EnvironmentCapture, ...]:
        """Captures of one experiment in insertion order."""
        return tuple(c for e, _, c in self.captures if e == experiment_id)

    def environments_by_run(self, experiment_id: str) -> dict[str, EnvironmentCapture]:
        """Captures of one experiment keyed by invocation id (later ones win)."""
        return {run: c for e, run, c in self.captures if e == experiment_id}


@dataclass
class FixedEnvironmentProbe:
    """`EnvironmentProbe` returning a fixed capture; records the models it was asked for."""

    capture_value: EnvironmentCapture = CAPTURE
    calls: list[tuple[str, ...]] = field(default_factory=list)

    def capture(self, models: Sequence[str]) -> EnvironmentCapture:
        """Return the fixed capture."""
        self.calls.append(tuple(models))
        return self.capture_value


class ListAlertSets:
    """`AlertSetSource` over fixed lists; a missing set raises `NotFoundError`."""

    def __init__(self, sets: Mapping[AlertSet, Sequence[tuple[str, str]]]) -> None:
        """Keep the lists."""
        self._sets = {key: tuple(value) for key, value in sets.items()}

    def alert_ids(self, alert_set: AlertSet) -> tuple[tuple[str, str], ...]:
        """The list of `alert_set`."""
        if alert_set not in self._sets:
            raise NotFoundError(f"{alert_set} not frozen")
        return self._sets[alert_set]

    def content_hash(self, alert_set: AlertSet) -> str:
        """Hash of the list."""
        return canonical_hash([list(pair) for pair in self.alert_ids(alert_set)])


class StubAlertSearch:
    """`AlertSearch` building synthetic alerts; chosen ids fail or are missing."""

    def __init__(self, *, failing: set[str] | None = None, missing: set[str] | None = None) -> None:
        """Configure which alert ids raise `ExternalServiceError` or `NotFoundError`."""
        self.failing = failing or set()
        self.missing = missing or set()

    def get_alert(self, scenario_id: str, alert_id: str) -> Alert:
        """A synthetic alert of `scenario_id`."""
        if alert_id in self.failing:
            raise ExternalServiceError("opensearch down")
        if alert_id in self.missing:
            raise NotFoundError(alert_id)
        return alert(alert_id, scenario_id=scenario_id)

    def search_alerts(
        self,
        scenario_id: str,
        window: TimeWindow,
        host: str | None = None,
        text: str | None = None,
        limit: int = 20,
    ) -> AlertSearchResult:
        """Not used by the runner."""
        raise NotImplementedError


@dataclass(frozen=True, slots=True)
class Script:
    """What a `ScriptedStrategy` does for one alert.

    `action`: `dismiss`, `escalate`, `raise` (an exception), `infra` (a forced
    infrastructure ESCALATE), `interrupt` (KeyboardInterrupt) or `wait` (wait up to 5 s for
    the alert's event, then dismiss). `release` names an alert whose event is set afterwards.
    """

    action: str = "dismiss"
    tool_statuses: tuple[str, ...] = ()
    coerced: int = 0
    gate_passed: tuple[bool, ...] = ()
    seconds: float = 10.0
    release: str = ""


class ScriptedStrategy:
    """Deterministic `TriageStrategy` that writes TOOL_CALL and GATE entries per its script."""

    def __init__(
        self,
        name: str,
        model: str,
        scripts: Mapping[str, Script],
        events: Mapping[str, threading.Event] | None = None,
    ) -> None:
        """Name the strategy and keep the per-alert scripts (default: dismiss)."""
        self._name = name
        self._model = model
        self._scripts = scripts
        self._events = events or {}
        self.seen: list[str] = []
        self.timeouts: list[str] = []

    @property
    def name(self) -> str:
        """The variant label."""
        return self._name

    @property
    def model(self) -> str:
        """The model."""
        return self._model

    def triage(self, alert_: Alert, context: RunContext) -> TriageOutcome:
        """Follow the alert's script."""
        self.seen.append(alert_.id)
        script = self._scripts.get(alert_.id, Script())
        if script.action == "wait" and not self._events[alert_.id].wait(timeout=5):
            self.timeouts.append(alert_.id)
        if script.action == "raise":
            raise RuntimeError("boom")
        if script.action == "interrupt":
            raise KeyboardInterrupt
        self._write(alert_.id, script, context)
        if script.release:
            self._events[script.release].set()
        return self._outcome(alert_.id, script, context)

    def _write(self, alert_id: str, script: Script, context: RunContext) -> None:
        base = LedgerEntry(
            run_id=context.run_id,
            alert_id=alert_id,
            strategy=self._name,
            model=self._model,
            prompt_template_version="t@v1",
            step=1,
            kind=EntryKind.TOOL_CALL,
            timestamp=T0,
        )
        for index, status in enumerate(script.tool_statuses):
            coercions = ["host"] if index < script.coerced else []
            context.ledger.append(replace(base, status=status, data={"coercions": coercions}))
        for passed in script.gate_passed:
            context.ledger.append(replace(base, kind=EntryKind.GATE, data={"passed": passed}))

    def _outcome(self, alert_id: str, script: Script, context: RunContext) -> TriageOutcome:
        infra = script.action == "infra"
        dismiss = script.action in {"dismiss", "wait"}
        decision = TriageDecision.DISMISS if dismiss else TriageDecision.ESCALATE
        return TriageOutcome(
            alert_id=alert_id,
            decision=decision,
            evidence=(),
            rationale="scripted",
            strategy=self._name,
            model=self._model,
            run_id=context.run_id,
            steps=len(script.tool_statuses),
            prompt_tokens=100,
            completion_tokens=10,
            seconds=script.seconds,
            forced=infra,
            forced_reason="model_timeout" if infra else "",
            forced_cause=ForcedCause.INFRASTRUCTURE if infra else None,
        )


@dataclass
class FakeStrategyBuilder:
    """`StrategyBuilder` returning `ScriptedStrategy`s; records every build call."""

    scripts: Mapping[str, Script] = field(default_factory=dict)
    events: Mapping[str, threading.Event] = field(default_factory=dict)
    unknown: set[str] = field(default_factory=set)
    builds: list[tuple[str, str, dict[str, object], str, dict[str, object]]] = field(
        default_factory=list
    )
    strategies: list[ScriptedStrategy] = field(default_factory=list)

    def build(self, config: RunConfig, flags: Mapping[str, object]) -> ScriptedStrategy:
        """Build a scripted strategy named `config.label`."""
        strategy, model, overrides, label = (
            config.strategy,
            config.model,
            config.overrides,
            config.label,
        )
        if strategy in self.unknown:
            raise ConfigurationError(f"unknown strategy {strategy}")
        self.builds.append((strategy, model, dict(overrides), label, dict(flags)))
        built = ScriptedStrategy(label, model, self.scripts, self.events)
        self.strategies.append(built)
        return built


class InMemoryLockStore:
    """`LockStore` over a dict."""

    def __init__(self) -> None:
        """Start without locks."""
        self.locks: dict[str, TestLock] = {}

    def read(self, experiment_id: str) -> TestLock | None:
        """The lock, if any."""
        return self.locks.get(experiment_id)

    def write(self, lock: TestLock) -> str:
        """Store the lock."""
        self.locks[lock.experiment_id] = lock
        return f"memory://{lock.experiment_id}/test.lock"


class StepClock:
    """A clock advancing by `step` on every call (thread-safe)."""

    def __init__(self, start: datetime = T0, step: timedelta = timedelta(seconds=1)) -> None:
        """Start at `start`."""
        self._now = start
        self._step = step
        self._lock = threading.Lock()

    def __call__(self) -> datetime:
        """The next time."""
        with self._lock:
            self._now += self._step
            return self._now


def counter_ids(prefix: str = "inv") -> Callable[[], str]:
    """A run-id factory returning `prefix-1`, `prefix-2`, ..."""
    state = {"n": 0}

    def new_id() -> str:
        state["n"] += 1
        return f"{prefix}-{state['n']}"

    return new_id


DEV_ALERTS: tuple[tuple[str, str], ...] = tuple(("devlab", f"a-{i}") for i in range(1, 5))
TEST_ALERTS: tuple[tuple[str, str], ...] = (("heldout", "t-1"), ("heldout", "t-2"))


def make_experiment(  # noqa: PLR0913 - a builder exposes every field tests override
    *,
    name: str = "e_test",
    alert_set: AlertSet = AlertSet.DEV_SAMPLE,
    models: tuple[str, ...] = ("m1",),
    configs: tuple[ExperimentConfig, ...] = (ExperimentConfig("react"),),
    limit: int | None = None,
    max_attempts: int = 2,
    seeds: tuple[int, ...] = (0,),
    flags: Mapping[str, object] | None = None,
) -> Experiment:
    """A small experiment (default: one react config on model m1, dev sample)."""
    return Experiment(
        name=name,
        alert_set=alert_set,
        models=models,
        configs=configs,
        default_seconds_per_alert=60.0,
        limit=limit,
        max_attempts=max_attempts,
        seeds=seeds,
        flags=flags if flags is not None else {"lenient_arguments": True},
    )
