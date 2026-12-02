"""Triage decision types, defined now so Phase 2 agents can be added without edits.

Phase 1 defines types only; decision logic arrives with the agents in Phase 2.
TriageBench is decision support: a DISMISS is a recommendation to an analyst, never an
automatic closure.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from triagebench.domain.query import QueryResult


class TriageDecision(StrEnum):
    """The recommendation an agent makes for one alert."""

    DISMISS = "dismiss"
    ESCALATE = "escalate"


@dataclass(frozen=True, slots=True)
class EvidenceItem:
    """One piece of evidence an agent relied on, with the query that produced it."""

    summary: str
    query_result: QueryResult | None = None


@dataclass(frozen=True, slots=True)
class TriageOutcome:
    """An agent's decision for one alert, with its evidence and rationale."""

    alert_id: str
    decision: TriageDecision
    evidence: tuple[EvidenceItem, ...]
    rationale: str
    strategy: str
    model: str
