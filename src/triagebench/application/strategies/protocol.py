"""The decision protocol shared by all LLM strategies (docs/PLAN_PHASE2.md).

Model output is untrusted input, so the final decision and the challenger's verdict are
pydantic models validated at this edge (ADR 0013). `DecisionParser` turns reply text into a
`ParsedDecision` or an error message that can be sent back to the model once.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from triagebench.domain.triage import TriageDecision

_FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL)
_THINK = re.compile(r"<think>.*?</think>", re.DOTALL)
MAX_RATIONALE_CHARS = 2000


class DecisionModel(BaseModel):
    """The final decision JSON every LLM strategy asks for (structured output)."""

    model_config = ConfigDict(extra="ignore")

    decision: Literal["dismiss", "escalate"]
    rationale: str = Field(min_length=1, max_length=MAX_RATIONALE_CHARS)
    evidence_steps: list[int] = Field(default_factory=list)
    benign_evidence_steps: list[int] = Field(default_factory=list)


class ChallengeModel(BaseModel):
    """The challenger's verdict on a proposed dismissal (ADR 0015)."""

    model_config = ConfigDict(extra="ignore")

    verdict: Literal["dismiss", "escalate"]
    argument: str = Field(min_length=1, max_length=MAX_RATIONALE_CHARS)


@dataclass(frozen=True, slots=True)
class ParsedDecision:
    """A validated decision with its cited investigation steps."""

    decision: TriageDecision
    rationale: str
    evidence_steps: tuple[int, ...] = ()
    benign_evidence_steps: tuple[int, ...] = ()

    @property
    def cited_steps(self) -> tuple[int, ...]:
        """All cited steps (evidence and benign evidence), sorted and unique."""
        return tuple(sorted(set(self.evidence_steps) | set(self.benign_evidence_steps)))


@dataclass(frozen=True, slots=True)
class ParseOutcome[T]:
    """Either a parsed value or the validation error to show the model."""

    value: T | None
    error: str = ""


def extract_json(text: str) -> str:
    """Return the JSON object in a reply (tolerates fences, think blocks, lone surrogates)."""
    valid = text.encode("utf-8", "replace").decode("utf-8")
    cleaned = _THINK.sub("", valid).strip()
    fenced = _FENCE.search(cleaned)
    if fenced:
        cleaned = fenced.group(1).strip()
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start == -1 or end < start:
        return cleaned
    return cleaned[start : end + 1]


def _describe(exc: ValidationError) -> str:
    return "; ".join(
        f"{'.'.join(str(p) for p in err['loc']) or 'reply'}: {err['msg']}" for err in exc.errors()
    )


class DecisionParser:
    """Validates decision and challenge replies; never raises on bad model output."""

    @property
    def decision_schema(self) -> dict[str, object]:
        """JSON Schema of the decision, sent as `response_schema`."""
        return DecisionModel.model_json_schema()

    @property
    def challenge_schema(self) -> dict[str, object]:
        """JSON Schema of the challenger's verdict."""
        return ChallengeModel.model_json_schema()

    def parse_decision(self, text: str) -> ParseOutcome[ParsedDecision]:
        """Validate a decision reply."""
        try:
            model = DecisionModel.model_validate_json(extract_json(text))
        except ValidationError as exc:
            return ParseOutcome(None, _describe(exc))
        return ParseOutcome(
            ParsedDecision(
                decision=TriageDecision(model.decision),
                rationale=model.rationale.strip(),
                evidence_steps=tuple(model.evidence_steps),
                benign_evidence_steps=tuple(model.benign_evidence_steps),
            )
        )

    def parse_challenge(self, text: str) -> ParseOutcome[ChallengeModel]:
        """Validate a challenger reply."""
        try:
            return ParseOutcome(ChallengeModel.model_validate_json(extract_json(text)))
        except ValidationError as exc:
            return ParseOutcome(None, _describe(exc))
