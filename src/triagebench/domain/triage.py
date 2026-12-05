"""Triage decisions, evidence-sufficiency gate results and outcomes.

TriageBench is decision support: a DISMISS is a recommendation to an analyst, never an
automatic closure.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from triagebench.domain.errors import InvariantViolationError
from triagebench.domain.query import QueryResult


class TriageDecision(StrEnum):
    """The recommendation an agent makes for one alert."""

    DISMISS = "dismiss"
    ESCALATE = "escalate"


class GateRequirement(StrEnum):
    """The conditions the evidence-sufficiency gate checks before allowing a DISMISS."""

    COVERAGE_VERIFIED = "coverage_verified"
    POSITIVE_BENIGN_EVIDENCE = "positive_benign_evidence"
    EMPTY_RESULTS_COVERED = "empty_results_covered"
    CHECKLIST_SATISFIED = "checklist_satisfied"


class ForcedCause(StrEnum):
    """Why an ESCALATE was forced by a rule instead of chosen by the model.

    `INFRASTRUCTURE` (model server errors and timeouts) is kept apart from the others so the
    analysis can re-run or exclude those alerts instead of crediting a strategy for them.
    """

    GATE = "gate"
    CHALLENGER = "challenger"
    TIE = "tie"
    NO_VALID_VOTE = "no_valid_vote"
    PARSE = "parse"
    BUDGET = "budget"
    INFRASTRUCTURE = "infrastructure"
    INTERNAL = "internal"


@dataclass(frozen=True, slots=True)
class GateResult:
    """One evaluation of the evidence-sufficiency gate.

    `unmet` lists the failed requirements; `messages` explains each in words an agent can act
    on (they are shown to the model in the extra investigation round).
    """

    unmet: tuple[GateRequirement, ...]
    messages: tuple[str, ...] = ()
    round_index: int = 0

    @property
    def passed(self) -> bool:
        """True if every requirement is met."""
        return not self.unmet


@dataclass(frozen=True, slots=True)
class EvidenceItem:
    """One piece of evidence an agent relied on, with the query that produced it."""

    summary: str
    query_result: QueryResult | None = None


@dataclass(frozen=True, slots=True)
class TriageOutcome:
    """A strategy's decision for one alert, with rationale and run accounting."""

    alert_id: str
    decision: TriageDecision
    evidence: tuple[EvidenceItem, ...]
    rationale: str
    strategy: str
    model: str
    run_id: str = ""
    steps: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    seconds: float = 0.0
    parse_failures: int = 0
    gate: GateResult | None = None
    # True when the decision is ESCALATE because a rule forced it (gate, budget, tie,
    # parse failure, challenger), not because the model chose it.
    forced: bool = False
    forced_reason: str = ""
    forced_cause: ForcedCause | None = None
    # Strategy-specific score in [0, 1] (classifier probability, vote share), if any.
    score: float | None = None

    def __post_init__(self) -> None:
        """Counts are non-negative; a forced outcome escalates and says why."""
        if min(self.steps, self.prompt_tokens, self.completion_tokens, self.parse_failures) < 0:
            raise InvariantViolationError("TriageOutcome counts must be >= 0")
        if self.forced and (
            self.decision is not TriageDecision.ESCALATE or not self.forced_reason.strip()
        ):
            raise InvariantViolationError("a forced outcome must ESCALATE and give a reason")
        if self.forced != (self.forced_cause is not None):
            raise InvariantViolationError("forced_cause is set exactly when forced is true")
        if self.score is not None and not 0.0 <= self.score <= 1.0:
            raise InvariantViolationError("score must be in [0, 1]")
