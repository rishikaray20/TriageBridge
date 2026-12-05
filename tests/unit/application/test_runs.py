"""TriageRunService: dev-only runs, deterministic sample, run-start entry, failures as data."""

from __future__ import annotations

from datetime import timedelta
from itertools import count

import pytest
from structlog.testing import capture_logs

from tests.builders import T0, alert
from tests.fakes_ledger import InMemoryLedgerStore
from triagebench.application.runs import (
    STRATEGY_ERROR,
    RunEnvironment,
    RunReport,
    SplitVerifier,
    TriageRunService,
    sample_order,
)
from triagebench.application.splits import SplitGuard
from triagebench.domain.alert import Alert
from triagebench.domain.errors import (
    ConfigurationError,
    IntegrityError,
    NotFoundError,
)
from triagebench.domain.investigation import TimeHorizon
from triagebench.domain.ledger import EntryKind, LedgerEntry
from triagebench.domain.splits import SplitManifest, SplitName
from triagebench.domain.time import TimeWindow
from triagebench.domain.triage import TriageDecision, TriageOutcome
from triagebench.ports.alerts import AlertSearchResult
from triagebench.ports.strategy import RunContext, TriageStrategy

pytestmark = pytest.mark.unit

SAMPLE_IDS = tuple(f"s-{index:02d}" for index in range(10))
MANIFEST = SplitManifest(
    dev_scenarios=("devlab", "devtwo"),
    test_scenarios=("heldout",),
    dev_sample_scenario="devlab",
    dev_sample_alert_ids=SAMPLE_IDS,
    label_method="m-v1",
    seed=7,
)


class StubAlerts:
    """`AlertSearch` over a dict keyed by (scenario, alert id); records lookups."""

    def __init__(self, alerts: list[Alert], misfiled: dict[tuple[str, str], Alert]) -> None:
        self._alerts = {(a.scenario_id, a.id): a for a in alerts} | misfiled
        self.lookups: list[tuple[str, str]] = []

    def get_alert(self, scenario_id: str, alert_id: str) -> Alert:
        self.lookups.append((scenario_id, alert_id))
        try:
            return self._alerts[(scenario_id, alert_id)]
        except KeyError:
            raise NotFoundError(alert_id) from None

    def search_alerts(
        self,
        scenario_id: str,
        window: TimeWindow,
        host: str | None = None,
        text: str | None = None,
        limit: int = 20,
    ) -> AlertSearchResult:
        raise NotImplementedError


def _split_guard_fits_the_protocol(guard: SplitGuard) -> SplitVerifier:
    """Type-checked only: the real `SplitGuard` satisfies `SplitVerifier` (mypy)."""
    return guard


class StubGuard:
    def __init__(self, manifest: SplitManifest = MANIFEST) -> None:
        self.manifest = manifest
        self.calls = 0

    def verify(self) -> SplitManifest:
        self.calls += 1
        return self.manifest


class StubStrategy:
    """Writes one tool step and a decision; raises for alert ids in `fail_on`."""

    def __init__(self, model: str, fail_on: frozenset[str] = frozenset()) -> None:
        self._model = model
        self._fail_on = fail_on
        self.seen: list[str] = []

    @property
    def name(self) -> str:
        return "stub"

    @property
    def model(self) -> str:
        return self._model

    def triage(self, alert: Alert, context: RunContext) -> TriageOutcome:
        self.seen.append(alert.id)
        if alert.id in self._fail_on:
            raise RuntimeError("boom")
        for step, kind in ((1, EntryKind.TOOL_CALL), (2, EntryKind.DECISION)):
            context.ledger.append(_entry(context.run_id, alert.id, step, kind))
        decision = TriageDecision.DISMISS if alert.id.endswith("0") else TriageDecision.ESCALATE
        return TriageOutcome(
            alert_id=alert.id,
            decision=decision,
            evidence=(),
            rationale="stub",
            strategy="stub",
            model=self._model,
            run_id=context.run_id,
            steps=2,
            prompt_tokens=100,
            completion_tokens=10,
            seconds=2.0,
            parse_failures=1 if alert.id.endswith("1") else 0,
        )


def _entry(run_id: str, alert_id: str, step: int, kind: EntryKind) -> LedgerEntry:
    return LedgerEntry(run_id, alert_id, "stub", "m", "stub@1", step, kind, T0)


class Recorder:
    def __init__(self) -> None:
        self.updates: list[tuple[str, int, int | None]] = []

    def update(self, task: str, done: int, total: int | None = None) -> None:
        self.updates.append((task, done, total))


def _alerts() -> list[Alert]:
    sample = [alert(alert_id, scenario_id="devlab") for alert_id in SAMPLE_IDS]
    return [*sample, alert("other-1", scenario_id="devtwo"), alert("t-1", scenario_id="heldout")]


class Harness:
    def __init__(
        self,
        fail_on: frozenset[str] = frozenset(),
        misfiled: dict[tuple[str, str], Alert] | None = None,
    ) -> None:
        self.alerts = StubAlerts(_alerts(), misfiled or {})
        self.guard = StubGuard()
        self.ledgers = InMemoryLedgerStore()
        self.strategies: list[StubStrategy] = []
        self.fail_on = fail_on
        run_ids = (f"run-{index}" for index in count(1))
        ticks = count()
        environment = RunEnvironment(
            horizon=TimeHorizon(look_back=timedelta(hours=2)),
            clock=lambda: T0 + timedelta(seconds=next(ticks)),
            new_run_id=lambda: next(run_ids),
        )
        self.service = TriageRunService(
            self._build, self.alerts, self.guard, self.ledgers, environment
        )

    def _build(self, name: str, model: str) -> TriageStrategy:
        if name != "stub":
            raise ConfigurationError(name)
        self.strategies.append(StubStrategy(model, self.fail_on))
        return self.strategies[-1]

    def entries(self, report: RunReport) -> list[LedgerEntry]:
        return list(self.ledgers.entries(report.ledger_location))


def test_sample_refuses_the_test_split() -> None:
    harness = Harness()
    with pytest.raises(ConfigurationError, match="dev split only"):
        harness.service.sample(SplitName.TEST, 2, "stub", "m")
    assert harness.alerts.lookups == []
    assert harness.ledgers.ledgers == {}


def test_one_refuses_alerts_outside_dev_scenarios() -> None:
    harness = Harness()
    with pytest.raises(NotFoundError, match="test-split alerts are refused"):
        harness.service.one("t-1", "stub", "m")
    assert {scenario for scenario, _ in harness.alerts.lookups} == {"devlab", "devtwo"}
    assert harness.ledgers.ledgers == {}


def test_one_finds_alerts_in_any_dev_scenario() -> None:
    harness = Harness()
    report = harness.service.one("other-1", "stub", "m")
    assert harness.guard.calls == 1
    assert [o.alert_id for o in report.outcomes] == ["other-1"]
    assert harness.alerts.lookups[0] == ("devlab", "other-1")
    start = harness.entries(report)[0]
    assert (start.data["mode"], start.data["scenarios"]) == ("one", ("devtwo",))


def test_one_rejects_an_alert_from_a_non_dev_scenario() -> None:
    harness = Harness(misfiled={("devlab", "x"): alert("x", scenario_id="heldout")})
    with pytest.raises(IntegrityError, match="non-dev"):
        harness.service.one("x", "stub", "m")


def test_sample_order_is_deterministic_and_prefix_stable() -> None:
    five = sample_order(MANIFEST, 5)
    assert five == sample_order(MANIFEST, 5)
    assert sample_order(MANIFEST, 8)[:5] == five
    assert sorted(sample_order(MANIFEST, len(SAMPLE_IDS))) == sorted(SAMPLE_IDS)
    assert list(sample_order(MANIFEST, len(SAMPLE_IDS))) != sorted(SAMPLE_IDS)


def test_every_strategy_sees_the_same_alerts() -> None:
    harness = Harness()
    first = harness.service.sample(SplitName.DEV, 4, "stub", "m1")
    second = harness.service.sample(SplitName.DEV, 4, "stub", "m2")
    assert [o.alert_id for o in first.outcomes] == list(sample_order(MANIFEST, 4))
    assert harness.strategies[0].seen == harness.strategies[1].seen
    assert first.run_id != second.run_id
    assert first.ledger_location != second.ledger_location


@pytest.mark.parametrize("n", [0, -1, len(SAMPLE_IDS) + 1])
def test_n_must_be_within_the_frozen_sample(n: int) -> None:
    with pytest.raises(ConfigurationError, match="n must be between 1 and 10"):
        Harness().service.sample(SplitName.DEV, n, "stub", "m")


def test_run_start_entry_comes_first_and_is_not_duplicated() -> None:
    harness = Harness()
    report = harness.service.sample(SplitName.DEV, 3, "stub", "m")
    entries = harness.entries(report)
    start = entries[0]
    assert (start.kind, start.run_id, start.step) == (EntryKind.RUN_START, "run-1", 0)
    assert (start.strategy, start.model, start.alert_id) == ("stub", "m", "")
    assert start.data["alert_ids"] == sample_order(MANIFEST, 3)
    assert start.data["n"] == 3
    assert start.data["split"] == "dev"
    assert start.data["split_hash"] == MANIFEST.content_hash()
    assert start.data["seed"] == 7
    assert start.data["horizon"] == {"look_back_seconds": 7200.0, "look_ahead_seconds": 3600.0}
    assert [e.kind for e in entries].count(EntryKind.DECISION) == 3
    assert len(entries) == 1 + 3 * 2
    assert harness.ledgers.verify(report.ledger_location).valid


def test_strategy_exception_is_recorded_as_forced_escalate() -> None:
    order = sample_order(MANIFEST, 3)
    harness = Harness(fail_on=frozenset({order[1]}))
    with capture_logs() as logs:
        report = harness.service.sample(SplitName.DEV, 3, "stub", "m")
    failed = report.outcomes[1]
    assert (failed.decision, failed.forced, failed.forced_reason) == (
        TriageDecision.ESCALATE,
        True,
        STRATEGY_ERROR,
    )
    assert failed.seconds == 1.0
    assert "RuntimeError: boom" in failed.rationale
    decision = [e for e in harness.entries(report) if e.alert_id == order[1]]
    assert [e.kind for e in decision] == [EntryKind.DECISION]
    assert decision[0].data["error"] == "RuntimeError: boom"
    assert decision[0].decision == "escalate"
    assert len(report.outcomes) == 3
    assert any(event["event"] == "strategy_raised" for event in logs)


def test_aggregates_and_logs() -> None:
    order = sample_order(MANIFEST, 10)
    harness = Harness(fail_on=frozenset({order[0]}))
    recorder = Recorder()
    with capture_logs() as logs:
        report = harness.service.sample(SplitName.DEV, 10, "stub", "m", recorder)
    dismiss = sum(1 for a in order[1:] if a.endswith("0"))
    assert report.decision_counts == {"dismiss": dismiss, "escalate": 10 - dismiss}
    assert report.forced_count == 1
    assert report.forced_reasons == {STRATEGY_ERROR: 1}
    assert report.forced_causes == {"internal": 1}
    assert report.parse_failures == sum(1 for a in order[1:] if a.endswith("1"))
    assert report.mean_steps == pytest.approx(9 * 2 / 10)
    assert report.mean_prompt_tokens == pytest.approx(90.0)
    assert report.mean_completion_tokens == pytest.approx(9.0)
    assert report.mean_seconds_per_alert > 0
    assert report.wall_seconds > 0
    assert report.summary()["alerts"] == 10
    assert recorder.updates[-1] == ("triage stub", 10, 10)
    assert len(recorder.updates) == 10
    events = [event["event"] for event in logs]
    assert events[0] == "run_started"
    assert events[-1] == "run_finished"
    assert all(event.get("run_id") == "run-1" for event in logs)
    assert all(event.get("component") == "triage-run" for event in logs)


def test_empty_report_aggregates_are_zero() -> None:
    report = RunReport("r", "s", "m", "memory://r", (), 0.0)
    assert (report.mean_steps, report.forced_count, report.decision_counts["dismiss"]) == (
        0.0,
        0,
        0,
    )


def test_unknown_strategy_fails_before_a_ledger_is_opened() -> None:
    harness = Harness()
    with pytest.raises(ConfigurationError):
        harness.service.sample(SplitName.DEV, 1, "nope", "m")
    assert harness.ledgers.ledgers == {}
