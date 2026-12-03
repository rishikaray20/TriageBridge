"""Decision parser, budget guard, alert view and ledger sanitising."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from datetime import UTC, datetime

import pytest

from tests.builders import alert
from tests.unit.application.strategies.support import ManualClock, result
from triagebench.application.strategies.alert_view import alert_variables, safe_raw_fields
from triagebench.application.strategies.budget import Budget, BudgetGuard
from triagebench.application.strategies.protocol import DecisionParser, extract_json
from triagebench.application.strategies.session import clean_text, preview, sanitize_entry
from triagebench.application.strategies.steps import InvestigationStep
from triagebench.domain.alert import Alert
from triagebench.domain.errors import InvariantViolationError
from triagebench.domain.ledger import EntryKind, LedgerEntry
from triagebench.domain.triage import TriageDecision

pytestmark = pytest.mark.unit


class TestDecisionParser:
    def test_valid_decision(self) -> None:
        text = '{"decision": "dismiss", "rationale": " ok ", "evidence_steps": [2, 1],'
        text += ' "benign_evidence_steps": [1], "extra": true}'
        parsed = DecisionParser().parse_decision(text).value
        assert parsed is not None
        assert parsed.decision is TriageDecision.DISMISS
        assert parsed.rationale == "ok"
        assert parsed.cited_steps == (1, 2)

    @pytest.mark.parametrize(
        "text",
        [
            "",
            "no json here",
            '{"decision": "close", "rationale": "x"}',
            '{"decision": "dismiss", "rationale": ""}',
            '{"decision": "dismiss", "rationale": "x", "evidence_steps": ["a"]}',
        ],
    )
    def test_invalid_decisions_explain_the_error(self, text: str) -> None:
        outcome = DecisionParser().parse_decision(text)
        assert outcome.value is None
        assert outcome.error

    def test_schemas_name_the_fields(self) -> None:
        parser = DecisionParser()
        assert "benign_evidence_steps" in str(parser.decision_schema)
        assert "verdict" in str(parser.challenge_schema)

    def test_challenge_parsing(self) -> None:
        parser = DecisionParser()
        good = parser.parse_challenge('{"verdict": "escalate", "argument": "x"}')
        assert good.value is not None
        assert good.value.verdict == "escalate"
        assert parser.parse_challenge('{"verdict": "x"}').error

    def test_extract_json(self) -> None:
        assert extract_json('pre {"a": 1} post') == '{"a": 1}'
        assert extract_json("<think>{x}</think> plain") == "plain"


class TestBudget:
    def test_limits_must_be_positive(self) -> None:
        with pytest.raises(InvariantViolationError):
            Budget(max_steps=0)

    def test_guard_tracks_tokens_and_time(self) -> None:
        clock = ManualClock()
        guard = BudgetGuard(Budget(max_tokens=10, max_seconds=5), clock)
        assert guard.exhausted() == ""
        guard.add_tokens(4)
        guard.add_tokens(-3)
        assert guard.tokens == 4
        clock.now = 6
        assert "wall-time" in guard.exhausted()
        assert guard.elapsed == 6
        guard.add_tokens(6)
        assert "token budget" in guard.exhausted()
        assert guard.budget.max_tokens == 10


class TestAlertView:
    def test_only_allowlisted_raw_fields_are_shown(self) -> None:
        raw_alert = alert()
        raw = {
            "full_log": "Jan  1 sshd[1]:   Failed password",
            "data": {
                "srcip": "10.9.9.9",
                "alert": {"metadata": {"attack_target": ["Web_Server"]}, "signature": "SIG"},
            },
            "id": "123.456",
            "rule": {"mitre": {"technique": ["Valid Accounts", "SSH"]}},
            "location": {"nested": "mapping is skipped"},
        }
        shown = dict(safe_raw_fields(_with_raw(raw_alert, raw)))
        assert shown == {
            "full_log": "Jan 1 sshd[1]: Failed password",
            "data.srcip": "10.9.9.9",
            "data.alert.signature": "SIG",
            "rule.mitre.technique": "Valid Accounts, SSH",
        }

    def test_long_values_are_truncated(self) -> None:
        shown = dict(safe_raw_fields(_with_raw(alert(), {"full_log": "a" * 1000})))
        assert len(shown["full_log"]) == 400

    def test_no_ids_scenario_or_provenance(self) -> None:
        variables = alert_variables(alert("secret-id", scenario_id="lab"))
        flat = str(variables)
        assert "secret-id" not in flat
        assert "lab_wazuh" not in flat
        assert variables["host"] == "web-1"


class TestLedgerHygiene:
    def test_clean_text_replaces_lone_surrogates(self) -> None:
        assert clean_text("a\ud800b") == "a?b"
        assert preview("x" * 10, limit=5) == "xx..."

    def test_sanitize_entry_makes_the_entry_hashable(self) -> None:
        entry = LedgerEntry(
            run_id="r",
            alert_id="a",
            strategy="s",
            model="m",
            prompt_template_version="t@v1",
            step=0,
            kind=EntryKind.MODEL_TURN,
            timestamp=datetime(2030, 1, 1, tzinfo=UTC),
            summary="\udcff",
            rationale="\ud800",
            arguments={"q": ["\ud800"]},
            data={"\ud801": {"k": "\ud802"}},
        )
        with pytest.raises(UnicodeEncodeError):
            entry.compute_hash()
        clean = sanitize_entry(entry)
        assert clean.compute_hash()
        assert clean.arguments["q"] == ("?",)

    def test_steps_start_at_one(self) -> None:
        with pytest.raises(InvariantViolationError):
            InvestigationStep(0, result("x"))
        assert InvestigationStep(1, result("x")).tool == "x"


def _with_raw(base: Alert, raw: Mapping[str, object]) -> Alert:
    return replace(base, raw=raw)
