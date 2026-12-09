"""Behaviour every `ResultsStore` implementation must show."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta
from typing import Any

import pytest

from tests.builders import T0
from tests.fakes_experiments import CAPTURE
from triagebench.domain.errors import IntegrityError
from triagebench.domain.experiment import DecisionRecord
from triagebench.domain.triage import ForcedCause, TriageDecision
from triagebench.ports.experiments import ResultsStore


def decision_record(
    alert_id: str = "a-1",
    attempt: int = 1,
    **changes: Any,  # noqa: ANN401 - field overrides of mixed types, checked by the dataclass
) -> DecisionRecord:
    """A complete synthetic record (every optional field set to a non-default)."""
    record = DecisionRecord(
        experiment_id="0123456789abcdef",
        config_id="cfg0000000000001",
        config_label="react",
        alert_id=alert_id,
        scenario_id="lab",
        strategy="react",
        model="m1",
        seed=3,
        decision=TriageDecision.ESCALATE,
        completed_at=T0 + timedelta(microseconds=123456),
        temperature=0.5,
        forced=True,
        forced_cause=ForcedCause.INFRASTRUCTURE,
        gate_triggered=True,
        steps=4,
        tool_calls=3,
        tool_errors=1,
        argument_repairs=2,
        prompt_tokens=1000,
        completion_tokens=50,
        seconds=12.5,
        parse_failures=1,
        score=0.25,
        run_id="inv-1-cfg",
        ledger_path="data/runs/inv-1-cfg.jsonl",
        attempt=attempt,
    )
    return replace(record, **changes)


class ResultsStoreContract:
    """Subclasses provide a `store` fixture."""

    def test_round_trip_keeps_every_field_in_insertion_order(self, store: ResultsStore) -> None:
        first = decision_record("b")
        second = decision_record(
            "a",
            decision=TriageDecision.DISMISS,
            forced=False,
            forced_cause=None,
            temperature=None,
            score=None,
        )
        store.append(first)
        store.append(second)
        assert store.records(first.experiment_id) == (first, second)
        assert store.records("ffffffffffffffff") == ()

    def test_attempts_append_and_duplicates_are_refused(self, store: ResultsStore) -> None:
        store.append(decision_record(attempt=1))
        store.append(decision_record(attempt=2))
        with pytest.raises(IntegrityError):
            store.append(decision_record(attempt=2))
        assert [r.attempt for r in store.records("0123456789abcdef")] == [1, 2]

    def test_environments_and_experiment_ids(self, store: ResultsStore) -> None:
        assert store.experiments() == ()
        store.save_environment("eeeeeeeeeeeeeeee", "inv-1", CAPTURE)
        store.save_environment("eeeeeeeeeeeeeeee", "inv-2", replace(CAPTURE, git_dirty=True))
        store.append(decision_record())
        assert store.environments("eeeeeeeeeeeeeeee") == (
            CAPTURE,
            replace(CAPTURE, git_dirty=True),
        )
        assert store.environments("0123456789abcdef") == ()
        assert store.experiments() == ("0123456789abcdef", "eeeeeeeeeeeeeeee")
        by_run = store.environments_by_run("eeeeeeeeeeeeeeee")
        assert dict(by_run) == {"inv-1": CAPTURE, "inv-2": replace(CAPTURE, git_dirty=True)}
        assert dict(store.environments_by_run("0123456789abcdef")) == {}
