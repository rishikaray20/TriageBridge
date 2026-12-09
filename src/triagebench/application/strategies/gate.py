"""The evidence-sufficiency gate: deterministic checks before a DISMISS (ADR 0014).

Plain code, not an LLM. A DISMISS passes only if the investigation steps show

1. verified coverage (`check_coverage`) of the required sources for the alert's host and a
   window that reaches the alert time (a window ending exactly at it counts);
2. a cited positive benign explanation: a retrieved (not derived) HIT from a
   positive-evidence tool; the class of an IP address is a fact, not an explanation;
3. no cited step that is empty without coverage, an error or unsupported;
4. every check of the alert's rule-group checklist, with a usable status.

The gate checks the form of the evidence, not its meaning: it cannot tell whether a cited
HIT really supports the benign hypothesis.

Ablations may enforce a subset of the requirements (`enforced`); requirements that are not
enforced are not evaluated and never produce a message.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from datetime import timedelta

from triagebench.application.strategies.checklist import (
    AlertRequirements,
    Checklist,
    RequiredCheck,
)
from triagebench.application.strategies.protocol import ParsedDecision
from triagebench.application.strategies.steps import InvestigationStep
from triagebench.domain.alert import Alert
from triagebench.domain.query import QueryStatus
from triagebench.domain.time import TimeWindow
from triagebench.domain.triage import GateRequirement, GateResult

COVERAGE_TOOL = "check_coverage"
UNUSABLE = frozenset({QueryStatus.ERROR, QueryStatus.UNSUPPORTED})
NOT_EVIDENCE = UNUSABLE | {QueryStatus.EMPTY_NO_COVERAGE}


class EvidenceSufficiencyGate:
    """Evaluates a proposed DISMISS against the investigation steps and the checklist."""

    def __init__(
        self, checklist: Checklist, enforced: Iterable[GateRequirement] | None = None
    ) -> None:
        """Use `checklist`; enforce `enforced` requirements (default: all four)."""
        self._checklist = checklist
        wanted = set(GateRequirement) if enforced is None else set(enforced)
        self._enforced = tuple(r for r in GateRequirement if r in wanted)

    @property
    def enforced(self) -> tuple[GateRequirement, ...]:
        """The requirements this gate checks, in `GateRequirement` order."""
        return self._enforced

    @property
    def checklist_version(self) -> int:
        """Version of the checklist, written to the ledger."""
        return self._checklist.version

    def requirements(self, alert: Alert) -> AlertRequirements:
        """The checklist requirements for the alert's rule groups."""
        return self._checklist.requirements_for(alert.rule_groups)

    def evaluate(
        self,
        alert: Alert,
        steps: Sequence[InvestigationStep],
        decision: ParsedDecision,
        round_index: int = 0,
    ) -> GateResult:
        """Return the unmet requirements and what the agent should do about each."""
        required = self.requirements(alert)
        by_number = {step.number: step for step in steps}
        evaluators = {
            GateRequirement.COVERAGE_VERIFIED: lambda: _coverage(alert, steps, required),
            GateRequirement.POSITIVE_BENIGN_EVIDENCE: lambda: self._positive(decision, by_number),
            GateRequirement.EMPTY_RESULTS_COVERED: lambda: _empty_results(decision, by_number),
            GateRequirement.CHECKLIST_SATISFIED: lambda: _checklist(steps, required),
        }
        checks = tuple((req, evaluators[req]()) for req in self._enforced)
        unmet = tuple(req for req, message in checks if message)
        messages = tuple(message for _, message in checks if message)
        return GateResult(unmet=unmet, messages=messages, round_index=round_index)

    def _positive(
        self, decision: ParsedDecision, by_number: Mapping[int, InvestigationStep]
    ) -> str:
        tools = self._checklist.positive_evidence_tools
        for number in decision.benign_evidence_steps:
            step = by_number.get(number)
            if step and _explains(step, tools):
                return ""
        missing = sorted(n for n in set(decision.benign_evidence_steps) if n not in by_number)
        note = f" Steps {missing} do not exist." if missing else ""
        return (
            "No positive benign explanation is cited. Find a result that shows why this "
            "activity is expected (a HIT from one of: "
            f"{', '.join(sorted(tools))}) and cite its step in benign_evidence_steps. "
            "Absence of bad signs is not enough, and an address class (private or public) "
            f"is not an explanation.{note}"
        )


def _explains(step: InvestigationStep, tools: frozenset[str]) -> bool:
    result = step.result
    return result.status is QueryStatus.HIT and not result.derived and step.tool in tools


def _coverage(alert: Alert, steps: Sequence[InvestigationStep], required: AlertRequirements) -> str:
    wanted = set(required.sources)
    for step in steps:
        result = step.result
        if (
            step.tool == COVERAGE_TOOL
            and result.status not in UNUSABLE
            and wanted <= set(result.coverage_verified)
            # With no named source, at least one source must be verified complete.
            and (bool(wanted) or bool(result.coverage_verified))
            and result.host == alert.host.name
            and _anchored(result.window, alert)
        ):
            return ""
    sources = ", ".join(f'"{s}"' for s in required.sources)
    around = f"start={_iso(alert, -1)}, end={_iso(alert, +1)}"
    named = f", sources=[{sources}]" if sources else ""
    return (
        f'Coverage is not verified. Call {COVERAGE_TOOL} with host="{alert.host.name}", '
        f"{around}{named} (a window around the alert time) and confirm that it reports "
        "complete coverage."
    )


def _anchored(window: TimeWindow | None, alert: Alert) -> bool:
    """The window reaches the alert time; a window that ends at it counts (ADR 0023)."""
    return window is not None and window.start <= alert.timestamp <= window.end


def _iso(alert: Alert, hours: int) -> str:
    return (alert.timestamp + timedelta(hours=hours)).isoformat()


def _empty_results(decision: ParsedDecision, by_number: Mapping[int, InvestigationStep]) -> str:
    bad = [
        f"{n} ({by_number[n].result.status})"
        for n in decision.cited_steps
        if n in by_number and by_number[n].result.status in NOT_EVIDENCE
    ]
    if not bad:
        return ""
    return (
        f"Cited steps {', '.join(bad)} are not evidence: an empty result counts only when "
        "its status is empty_with_coverage, and errors prove nothing. Re-run them where "
        "coverage is verified, or stop citing them."
    )


def _satisfied(check: RequiredCheck, steps: Sequence[InvestigationStep]) -> bool:
    return any(
        step.tool == check.tool
        and step.result.status not in UNUSABLE
        and (check.source is None or check.source in step.result.sources)
        for step in steps
    )


def _checklist(steps: Sequence[InvestigationStep], required: AlertRequirements) -> str:
    missing = [check.describe() for check in required.checks if not _satisfied(check, steps)]
    if not missing:
        return ""
    groups = ", ".join(required.matched_groups)
    return (
        f"The checklist for rule groups [{groups}] is incomplete. Run successfully: "
        f"{'; '.join(missing)}."
    )
