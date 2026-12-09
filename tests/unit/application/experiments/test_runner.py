"""ExperimentRunner: order, resume, retries, failures as data, interruption, workers, guards."""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterable
from concurrent import futures
from dataclasses import dataclass, field, replace

import pytest

from tests.fakes_experiments import (
    CAPTURE,
    DEV_ALERTS,
    TEST_ALERTS,
    FakeStrategyBuilder,
    FixedEnvironmentProbe,
    InMemoryResultsStore,
    ListAlertSets,
    Script,
    StepClock,
    StubAlertSearch,
    counter_ids,
    make_experiment,
)
from tests.fakes_ledger import InMemoryLedgerStore
from triagebench.application.experiments import runner as runner_module
from triagebench.application.experiments.decisions import ALERT_LOOKUP_FAILED, PairResult
from triagebench.application.experiments.lock import TestLock, TestRunPermission
from triagebench.application.experiments.runner import (
    ExperimentPorts,
    ExperimentRunner,
    ProgressEvent,
    RunOptions,
)
from triagebench.application.experiments.spec import Experiment, ExperimentConfig
from triagebench.application.runs import STRATEGY_ERROR, RunEnvironment
from triagebench.domain.errors import ConfigurationError, IntegrityError, NotFoundError
from triagebench.domain.experiment import AlertSet, canonical_hash
from triagebench.domain.investigation import TimeHorizon
from triagebench.domain.ledger import EntryKind, LedgerEntry
from triagebench.domain.triage import ForcedCause, TriageDecision

pytestmark = pytest.mark.unit


@dataclass
class Harness:
    """A runner wired to fakes, re-usable across invocations (resume tests)."""

    builder: FakeStrategyBuilder = field(default_factory=FakeStrategyBuilder)
    alerts: StubAlertSearch = field(default_factory=StubAlertSearch)
    results: InMemoryResultsStore = field(default_factory=InMemoryResultsStore)
    ledgers: InMemoryLedgerStore = field(default_factory=InMemoryLedgerStore)
    probe: FixedEnvironmentProbe = field(default_factory=FixedEnvironmentProbe)
    ids: Callable[[], str] = field(default_factory=counter_ids)

    def runner(self) -> ExperimentRunner:
        sets = ListAlertSets({AlertSet.DEV_SAMPLE: DEV_ALERTS, AlertSet.TEST_SAMPLE: TEST_ALERTS})
        ports = ExperimentPorts(
            self.builder, self.alerts, sets, self.results, self.ledgers, self.probe
        )
        return ExperimentRunner(ports, RunEnvironment(TimeHorizon(), StepClock(), self.ids))

    def entries(self, run_id: str) -> list[LedgerEntry]:
        return self.ledgers.ledgers[run_id].entries


def test_runs_every_pair_in_model_then_config_order_and_records_tallies() -> None:
    harness = Harness()
    harness.builder.scripts = {
        "a-1": Script(
            tool_statuses=("hit", "error", "skipped"), coerced=2, gate_passed=(False, True)
        ),
        "a-2": Script("escalate", tool_statuses=("hit",), gate_passed=(True,)),
    }
    experiment = make_experiment(
        models=("m1", "m2"),
        configs=(ExperimentConfig("react"), ExperimentConfig("cot", models=("m2",))),
    )
    events: list[ProgressEvent] = []
    report = harness.runner().run(experiment, RunOptions(progress=events.append))
    assert [(b[0], b[1]) for b in harness.builder.builds] == [
        ("react", "m1"),
        ("react", "m2"),
        ("cot", "m2"),
    ]
    assert harness.builder.builds[0][4] == {"lenient_arguments": True}
    assert len(report.records) == 12
    assert [r.model for r in report.records] == ["m1"] * 4 + ["m2"] * 8
    first = report.records[0]
    assert (first.alert_id, first.decision, first.attempt) == ("a-1", TriageDecision.DISMISS, 1)
    assert (first.tool_calls, first.tool_errors, first.argument_repairs) == (2, 1, 2)
    assert first.gate_triggered
    second = report.records[1]
    assert (second.tool_calls, second.gate_triggered, second.decision) == (1, False, "escalate")
    assert report.records[2].tool_calls == 0
    assert first.ledger_path == f"memory://inv-1-{first.config_id}"
    assert first.run_id == f"inv-1-{first.config_id}"
    assert (first.prompt_tokens, first.seconds, first.scenario_id) == (100, 10.0, "devlab")
    assert harness.results.records(experiment.experiment_id) == report.records
    assert harness.results.environments(experiment.experiment_id) == (CAPTURE,)
    assert harness.probe.calls == [("m1", "m2")]
    assert [(e.done, e.total) for e in events] == [(n, 12) for n in range(1, 13)]
    assert events[-1].eta_seconds == 0.0
    assert events[0].eta_seconds > 0
    assert report.summary()["recorded"] == 12
    assert (report.total_pairs, report.already_complete, report.remaining) == (12, 0, 0)
    assert not report.interrupted


def test_each_config_ledger_starts_with_run_start_and_verifies() -> None:
    harness = Harness()
    experiment = make_experiment(limit=2)
    report = harness.runner().run(experiment)
    (config,) = experiment.expand()
    run_id = f"inv-1-{config.config_id}"
    entries = harness.entries(run_id)
    start = entries[0]
    assert start.kind is EntryKind.RUN_START
    assert start.data["experiment_id"] == experiment.experiment_id
    assert start.data["alert_ids"] == ("a-1", "a-2")
    assert start.data["alert_set_hash"] == canonical_hash([list(p) for p in DEV_ALERTS])
    assert start.data["limit"] == 2
    assert start.data["post_hoc"] is False
    assert start.data["mode"] == "experiment"
    assert harness.ledgers.verify(f"memory://{run_id}").valid
    assert dict(report.ledgers) == {config.config_id: f"memory://{run_id}"}


def test_resume_skips_complete_pairs_and_retries_infrastructure_failures() -> None:
    harness = Harness()
    harness.builder.scripts = {"a-2": Script("infra"), "a-3": Script("infra")}
    experiment = make_experiment(max_attempts=2)
    first = harness.runner().run(experiment)
    assert [r.retryable for r in first.records] == [False, True, True, False]
    harness.builder.scripts = {"a-3": Script("infra")}
    second = harness.runner().run(experiment)
    assert [(r.alert_id, r.attempt) for r in second.records] == [("a-2", 2), ("a-3", 2)]
    assert (second.already_complete, second.planned) == (2, 2)
    assert second.records[0].run_id.startswith("inv-2-")
    third = harness.runner().run(experiment)
    assert third.records == ()
    assert third.planned == 0
    assert len(harness.results.environments(experiment.experiment_id)) == 2
    assert harness.probe.calls == [("m1",), ("m1",)]


def test_strategy_errors_and_store_outages_become_forced_escalates() -> None:
    harness = Harness(alerts=StubAlertSearch(failing={"a-2"}))
    harness.builder.scripts = {"a-1": Script("raise")}
    report = harness.runner().run(make_experiment(limit=2))
    internal, infra = report.records
    assert (internal.forced_cause, internal.decision) == (ForcedCause.INTERNAL, "escalate")
    assert not internal.retryable
    assert infra.forced_cause is ForcedCause.INFRASTRUCTURE
    assert infra.retryable
    decisions = [e for e in harness.entries(internal.run_id) if e.kind is EntryKind.DECISION]
    assert [e.data["forced_reason"] for e in decisions] == [STRATEGY_ERROR, ALERT_LOOKUP_FAILED]
    assert decisions[0].data["forced_cause"] == "internal"
    assert "RuntimeError: boom" in decisions[0].rationale


def test_missing_alert_aborts_but_keeps_recorded_pairs() -> None:
    harness = Harness(alerts=StubAlertSearch(missing={"a-2"}))
    experiment = make_experiment()
    with pytest.raises(NotFoundError):
        harness.runner().run(experiment)
    assert [r.alert_id for r in harness.results.records(experiment.experiment_id)] == ["a-1"]


type _Futures = set[futures.Future[PairResult]]


def _interrupting_wait(
    calls: set[int],
) -> Callable[[Iterable[futures.Future[PairResult]], float | None, str], tuple[_Futures, _Futures]]:
    """`concurrent.futures.wait` that raises KeyboardInterrupt (Ctrl-C) on chosen calls."""
    counter = iter(range(1, 1000))

    def fake(
        fs: Iterable[futures.Future[PairResult]],
        timeout: float | None = None,
        return_when: str = futures.ALL_COMPLETED,
    ) -> tuple[_Futures, _Futures]:
        if next(counter) in calls:
            raise KeyboardInterrupt
        done, pending = futures.wait(fs, timeout=timeout, return_when=return_when)
        return set(done), set(pending)

    return fake


def test_ctrl_c_stops_scheduling_finishes_in_flight_work_and_resumes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    harness = Harness()
    experiment = make_experiment()
    monkeypatch.setattr(runner_module, "wait", _interrupting_wait({1}))
    report = harness.runner().run(experiment)
    assert report.interrupted
    assert [r.alert_id for r in report.records] == ["a-1"]
    assert (report.abandoned, report.remaining) == (0, 3)
    monkeypatch.undo()
    resumed = harness.runner().run(experiment)
    assert [r.alert_id for r in resumed.records] == ["a-2", "a-3", "a-4"]


def test_second_ctrl_c_abandons_in_flight_work(monkeypatch: pytest.MonkeyPatch) -> None:
    harness = Harness()
    experiment = make_experiment()
    monkeypatch.setattr(runner_module, "wait", _interrupting_wait({1, 2}))
    report = harness.runner().run(experiment)
    assert (report.interrupted, report.abandoned, report.records) == (True, 1, ())
    monkeypatch.undo()
    assert len(harness.runner().run(experiment).records) == 4


def test_keyboard_interrupt_inside_a_strategy_interrupts_the_run() -> None:
    harness = Harness()
    harness.builder.scripts = {"a-2": Script("interrupt")}
    report = harness.runner().run(make_experiment())
    assert report.interrupted
    assert [r.alert_id for r in report.records] == ["a-1"]


def test_progress_callback_interrupt_is_handled_on_the_calling_thread() -> None:
    def stop(event: ProgressEvent) -> None:
        if event.done == 2:
            raise KeyboardInterrupt

    report = Harness().runner().run(make_experiment(), RunOptions(progress=stop))
    assert report.interrupted
    assert len(report.records) == 2


def test_worker_pool_runs_pairs_concurrently() -> None:
    harness = Harness()
    harness.builder.events = {"a-1": threading.Event()}
    harness.builder.scripts = {"a-1": Script("wait"), "a-2": Script(release="a-1")}
    report = harness.runner().run(make_experiment(limit=2), RunOptions(workers=2))
    # a-1 can only finish because a-2 ran while it waited; completion order is a race
    # (a-2 releases a-1 before returning), so only the set of records is asserted.
    assert harness.builder.strategies[0].timeouts == []
    assert sorted(r.alert_id for r in report.records) == ["a-1", "a-2"]


def _test_experiment() -> Experiment:
    return make_experiment(alert_set=AlertSet.TEST_SAMPLE)


def _permission(
    experiment: Experiment, *, key: str = "", post_hoc: bool = False
) -> TestRunPermission:
    lock = TestLock(
        experiment.experiment_id,
        CAPTURE.git_sha,
        key or CAPTURE.reproducibility_key(),
        canonical_hash([list(p) for p in TEST_ALERTS]),
        CAPTURE.captured_at,
    )
    return TestRunPermission(lock, post_hoc=post_hoc)


def test_test_sample_needs_a_matching_permission() -> None:
    experiment = _test_experiment()
    runner = Harness().runner()
    with pytest.raises(ConfigurationError, match="test sample"):
        runner.run(experiment)
    with pytest.raises(ConfigurationError, match="test sample"):
        runner.run(experiment, RunOptions(permission=_permission(make_experiment())))
    with pytest.raises(IntegrityError, match="environment changed"):
        runner.run(experiment, RunOptions(permission=_permission(experiment, key="x" * 64)))
    report = runner.run(experiment, RunOptions(permission=_permission(experiment)))
    assert [r.alert_id for r in report.records] == ["t-1", "t-2"]
    assert not report.post_hoc


def test_post_hoc_permission_runs_despite_a_changed_environment_and_is_marked() -> None:
    harness = Harness()
    experiment = _test_experiment()
    permission = _permission(experiment, key="x" * 64, post_hoc=True)
    report = harness.runner().run(experiment, RunOptions(permission=permission))
    assert report.post_hoc
    assert report.summary()["post_hoc"] is True
    assert all(record.post_hoc for record in report.records)
    start = harness.entries(report.records[0].run_id)[0]
    assert start.data["post_hoc"] is True


@pytest.mark.parametrize(
    ("experiment", "options", "message"),
    [
        (make_experiment(), RunOptions(workers=0), "workers"),
    ],
)
def test_invalid_run_requests(experiment: Experiment, options: RunOptions, message: str) -> None:
    with pytest.raises(ConfigurationError, match=message):
        Harness().runner().run(experiment, options)


def test_unknown_strategy_fails_before_any_record() -> None:
    harness = Harness()
    harness.builder.unknown = {"react"}
    experiment = make_experiment()
    with pytest.raises(ConfigurationError, match="unknown strategy"):
        harness.runner().run(experiment)
    assert harness.results.records(experiment.experiment_id) == ()


def test_temperature_and_seed_reach_the_builder_and_the_records() -> None:
    harness = Harness()
    experiment = replace(make_experiment(), temperatures=(0.7,), seeds=(5,))
    report = harness.runner().run(experiment, RunOptions())
    assert report.records
    assert {(r.temperature, r.seed) for r in report.records} == {(0.7, 5)}
    assert not any(record.post_hoc for record in report.records)
