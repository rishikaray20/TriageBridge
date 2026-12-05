"""Builders for evaluation tests: scored decisions and decision records (synthetic only)."""

from __future__ import annotations

from datetime import timedelta

from tests.builders import T0
from triagebench.domain.experiment import DecisionRecord
from triagebench.domain.triage import ForcedCause, TriageDecision
from triagebench.evaluation.metrics import ScoredDecision


def scored(  # noqa: PLR0913 - a builder exposes every field it lets tests override
    alert_id: str,
    *,
    attack: bool,
    escalated: bool,
    scenario: str = "lab",
    config: str = "cfg-a",
    model: str = "m-small",
    step: str | None = None,
    parse_failed: bool = False,
    forced: ForcedCause | None = None,
    tokens: int = 0,
    seconds: float = 0.0,
) -> ScoredDecision:
    """A scored decision; attack alerts default to step `scan`."""
    return ScoredDecision(
        alert_id=alert_id,
        scenario_id=scenario,
        config_id=config,
        model=model,
        is_attack=attack,
        escalated=escalated,
        attack_step=(step or "scan") if attack else None,
        parse_failed=parse_failed,
        forced_cause=forced,
        tokens=tokens,
        seconds=seconds,
    )


def cells(
    tp: int, fn: int, fp: int, tn: int, *, scenario: str = "lab", config: str = "cfg-a"
) -> list[ScoredDecision]:
    """Decisions with the given confusion counts (ids `<scenario>-<index>`)."""
    rows: list[ScoredDecision] = []
    plan = [(True, True)] * tp + [(True, False)] * fn + [(False, True)] * fp + [(False, False)] * tn
    for index, (attack, escalated) in enumerate(plan):
        rows.append(
            scored(
                f"{scenario}-{index:05d}",
                attack=attack,
                escalated=escalated,
                scenario=scenario,
                config=config,
            )
        )
    return rows


def record(  # noqa: PLR0913 - a builder exposes every field it lets tests override
    alert_id: str,
    *,
    escalate: bool,
    config: str = "cfg-a",
    label: str = "react",
    model: str = "m-small",
    scenario: str = "lab",
    experiment: str = "exp-1",
    attempt: int = 1,
    forced: ForcedCause | None = None,
    run_id: str = "run-1",
    ledger_path: str = "memory://run-1",
    parse_failures: int = 0,
) -> DecisionRecord:
    """A decision record (forced records always ESCALATE)."""
    return DecisionRecord(
        experiment_id=experiment,
        config_id=config,
        config_label=label,
        alert_id=alert_id,
        scenario_id=scenario,
        strategy=label,
        model=model,
        seed=0,
        decision=TriageDecision.ESCALATE if escalate or forced else TriageDecision.DISMISS,
        completed_at=T0 + timedelta(minutes=attempt),
        forced=forced is not None,
        forced_cause=forced,
        prompt_tokens=100,
        completion_tokens=20,
        seconds=2.5,
        parse_failures=parse_failures,
        run_id=run_id,
        ledger_path=ledger_path,
        attempt=attempt,
    )
