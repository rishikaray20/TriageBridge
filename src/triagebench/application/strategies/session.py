"""Per-alert triage session: model calls, tool steps, budgets, accounting and the ledger.

Every model call writes a MODEL_TURN entry and every tool call a TOOL_CALL entry; the session
ends with exactly one DECISION entry. Failures that end the triage (model errors, exhausted
token or wall budgets, unparseable decisions) raise `ForcedEscalation`, which the strategy
base class turns into a forced ESCALATE.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime

from triagebench.application.strategies.budget import Budget, BudgetGuard
from triagebench.application.strategies.steps import InvestigationStep
from triagebench.application.tools.registry import ToolRegistry
from triagebench.domain.alert import Alert
from triagebench.domain.errors import ExternalServiceError, TriageBenchError
from triagebench.domain.investigation import InvestigationContext
from triagebench.domain.ledger import EntryKind, LedgerEntry
from triagebench.domain.llm import ChatMessage, GenerationParams, ModelResponse, ToolCall, ToolSpec
from triagebench.domain.triage import (
    EvidenceItem,
    ForcedCause,
    GateResult,
    TriageDecision,
    TriageOutcome,
)
from triagebench.ports.llm import ChatModel
from triagebench.ports.strategy import RunContext

PREVIEW_CHARS = 300


class ForcedEscalation(TriageBenchError):  # noqa: N818 - control flow, not a failure name
    """Ends a triage with a forced ESCALATE; `reason` and `cause` go to the ledger and outcome."""

    def __init__(self, reason: str, cause: ForcedCause = ForcedCause.INTERNAL) -> None:
        """Keep the reason and its category."""
        super().__init__(reason)
        self.reason = reason
        self.cause = cause


class DecisionParseError(ForcedEscalation):
    """The model did not produce a valid decision after one repair attempt."""

    def __init__(self, reason: str) -> None:
        """A parse failure is always `ForcedCause.PARSE`."""
        super().__init__(reason, ForcedCause.PARSE)


@dataclass(frozen=True, slots=True)
class SessionIdentity:
    """Who is triaging: strategy name, model id and the main template's `name@version`."""

    strategy: str
    model: str
    template_version: str


@dataclass(frozen=True, slots=True)
class Clocks:
    """A monotonic clock (seconds, for budgets) and a UTC wall clock (for timestamps)."""

    monotonic: Callable[[], float]
    wall: Callable[[], datetime]


@dataclass(frozen=True, slots=True)
class Verdict:
    """What a strategy decided, before accounting is attached."""

    decision: TriageDecision
    rationale: str
    evidence_steps: tuple[int, ...] = ()
    benign_evidence_steps: tuple[int, ...] = ()
    forced_reason: str = ""
    gate: GateResult | None = None
    score: float | None = None
    # Strategy-specific facts for the DECISION entry (votes, challenger verdict).
    details: Mapping[str, object] = field(default_factory=dict)
    forced_cause: ForcedCause | None = None

    @classmethod
    def forced(cls, reason: str, cause: ForcedCause, gate: GateResult | None = None) -> Verdict:
        """A forced ESCALATE with its cause."""
        return cls(
            TriageDecision.ESCALATE, reason, forced_reason=reason, gate=gate, forced_cause=cause
        )


def _forced_cause(verdict: Verdict) -> ForcedCause:
    """The verdict's cause; a forced verdict built without one counts as INTERNAL."""
    return verdict.forced_cause or ForcedCause.INTERNAL


def preview(text: str, limit: int = PREVIEW_CHARS) -> str:
    """At most `limit` characters of `text` for the ledger."""
    return text if len(text) <= limit else text[: limit - 3] + "..."


def clean_text(text: str) -> str:
    """Replace what UTF-8 cannot encode (lone surrogates from model output) with '?'."""
    return text.encode("utf-8", "replace").decode("utf-8")


def clean_json(value: object) -> object:
    """`clean_text` applied to every string (keys included) of a JSON-like value."""
    if isinstance(value, str):
        return clean_text(value)
    if isinstance(value, Mapping):
        return clean_mapping(value)
    if isinstance(value, tuple | list):
        return [clean_json(item) for item in value]
    return value


def clean_mapping(value: Mapping[str, object]) -> dict[str, object]:
    """`clean_json` for a JSON object."""
    return {clean_text(str(k)): clean_json(v) for k, v in value.items()}


def sanitize_entry(entry: LedgerEntry) -> LedgerEntry:
    """A copy of `entry` whose model-derived strings are valid UTF-8 (hash-safe)."""
    return replace(
        entry,
        tool=clean_text(entry.tool),
        status=clean_text(entry.status),
        summary=clean_text(entry.summary),
        decision=clean_text(entry.decision),
        rationale=clean_text(entry.rationale),
        arguments=clean_mapping(entry.arguments),
        data=clean_mapping(entry.data),
    )


class TriageSession:
    """Mutable state of one alert's triage. Not shared between alerts or threads."""

    def __init__(
        self,
        alert: Alert,
        context: RunContext,
        identity: SessionIdentity,
        model: ChatModel,
        budget: Budget,
        clocks: Clocks,
    ) -> None:
        """Start the budget clock."""
        self.alert = alert
        self.context = context
        self.identity = identity
        self.investigation = InvestigationContext(alert, context.horizon)
        self.budget = budget
        self._model = model
        self._wall = clocks.wall
        self._guard = BudgetGuard(budget, clocks.monotonic)
        self.steps: list[InvestigationStep] = []
        self.total_steps = 0
        self.prompt_tokens = 0
        self.completion_tokens = 0
        self.parse_failures = 0
        self.phase = "investigate"
        self.sample: int | None = None
        self.last_gate: GateResult | None = None
        self.templates: set[str] = {identity.template_version}

    def start_sample(self, index: int) -> None:
        """Begin an independent investigation (self-consistency); step numbers restart."""
        self.sample = index
        self.steps = []
        self.phase = "investigate"

    def complete(
        self,
        messages: Sequence[ChatMessage],
        params: GenerationParams,
        tools: Sequence[ToolSpec] = (),
        schema: Mapping[str, object] | None = None,
    ) -> ModelResponse:
        """Call the model within budget and record the turn.

        Raises:
            ForcedEscalation: If a budget is exhausted or the model fails.
        """
        reason = self._guard.exhausted()
        if reason:
            raise ForcedEscalation(reason, ForcedCause.BUDGET)
        try:
            response = self._model.complete(messages, tools or None, schema, params)
        except ExternalServiceError as exc:
            self._write(
                replace(self._blank(EntryKind.MODEL_TURN), status="error", summary=str(exc))
            )
            msg = f"model error: {exc}"
            raise ForcedEscalation(msg, ForcedCause.INFRASTRUCTURE) from exc
        self._account(response)
        return response

    def execute(self, registry: ToolRegistry, call: ToolCall) -> InvestigationStep:
        """Run one tool call as the next numbered step and record it."""
        result = registry.execute(call, self.investigation)
        step = InvestigationStep(len(self.steps) + 1, result, call.arguments)
        self.steps.append(step)
        self.total_steps += 1
        data: dict[str, object] = {
            "coverage_verified": [str(s) for s in result.coverage_verified],
            "host": result.host,
            "window": _window(step),
            "sources": [str(s) for s in result.sources],
            "row_count": result.row_count,
            "truncated": result.truncated,
            "detail": result.detail,
            "query_echo": dict(result.query_echo),
            "coercions": list(result.coercions),
            "derived": result.derived,
        }
        entry = replace(
            self._blank(EntryKind.TOOL_CALL),
            tool=result.tool,
            arguments=dict(call.arguments),
            status=str(result.status),
            summary=result.summary,
            data={**self._tags(), **data},
        )
        self._write(entry)
        return step

    def record_skipped_call(self, call: ToolCall, reason: str) -> None:
        """Record a tool call that was not run (loop detection, step budget)."""
        entry = replace(
            self._blank(EntryKind.TOOL_CALL),
            tool=call.name,
            arguments=dict(call.arguments),
            status="skipped",
            summary=reason,
        )
        self._write(entry)

    def record_parse_failure(self, error: str, content: str, *, final: bool) -> None:
        """Record an invalid decision reply."""
        self.parse_failures += 1
        entry = replace(
            self._blank(EntryKind.PARSE_FAILURE),
            status="final" if final else "repairable",
            summary=preview(error),
            data={**self._tags(), "content_preview": preview(content)},
        )
        self._write(entry)

    def record(self, kind: EntryKind, data: Mapping[str, object], **text: str) -> None:
        """Record a GATE or CHALLENGE entry with `data` and optional decision/rationale."""
        entry = replace(
            self._blank(kind),
            decision=text.get("decision", ""),
            rationale=text.get("rationale", ""),
            summary=text.get("summary", ""),
            data={**self._tags(), **data},
        )
        self._write(entry)

    def finish(self, verdict: Verdict) -> TriageOutcome:
        """Write the DECISION entry and return the outcome with full accounting."""
        forced = bool(verdict.forced_reason)
        data = {
            "evidence_steps": list(verdict.evidence_steps),
            "benign_evidence_steps": list(verdict.benign_evidence_steps),
            "forced": forced,
            "forced_reason": verdict.forced_reason,
            "forced_cause": str(_forced_cause(verdict)) if forced else None,
            "score": verdict.score,
            "steps": self.total_steps,
            "parse_failures": self.parse_failures,
            "gate_unmet": [str(r) for r in verdict.gate.unmet] if verdict.gate else None,
            "templates": sorted(self.templates),
            **verdict.details,
        }
        self.phase = "decision"
        entry = replace(
            self._blank(EntryKind.DECISION),
            decision=str(verdict.decision),
            rationale=verdict.rationale,
            prompt_tokens=self.prompt_tokens,
            completion_tokens=self.completion_tokens,
            latency_seconds=round(self._guard.elapsed, 3),
            data={**self._tags(), **data},
        )
        self._write(entry)
        return self._outcome(verdict, forced=forced)

    def _outcome(self, verdict: Verdict, *, forced: bool) -> TriageOutcome:
        cited = set(verdict.evidence_steps) | set(verdict.benign_evidence_steps)
        evidence = tuple(
            EvidenceItem(f"[step {s.number}] {s.result.summary}")
            for s in self.steps
            if s.number in cited
        )
        return TriageOutcome(
            alert_id=self.alert.id,
            decision=verdict.decision,
            evidence=evidence,
            rationale=verdict.rationale,
            strategy=self.identity.strategy,
            model=self.identity.model,
            run_id=self.context.run_id,
            steps=self.total_steps,
            prompt_tokens=self.prompt_tokens,
            completion_tokens=self.completion_tokens,
            seconds=self._guard.elapsed,
            parse_failures=self.parse_failures,
            gate=verdict.gate,
            forced=forced,
            forced_reason=verdict.forced_reason,
            forced_cause=_forced_cause(verdict) if forced else None,
            score=verdict.score,
        )

    def _account(self, response: ModelResponse) -> None:
        self.prompt_tokens += response.prompt_tokens
        self.completion_tokens += response.completion_tokens
        self._guard.add_tokens(response.total_tokens)
        data = {
            **self._tags(),
            "cached": response.cached,
            "seed": response.seed,
            "model_digest": response.model_digest,
            "tool_calls": [call.name for call in response.tool_calls],
            "content_preview": preview(response.content),
        }
        entry = replace(
            self._blank(EntryKind.MODEL_TURN),
            status="ok",
            prompt_tokens=response.prompt_tokens,
            completion_tokens=response.completion_tokens,
            latency_seconds=response.latency_seconds,
            data=data,
        )
        self._write(entry)

    def _tags(self) -> dict[str, object]:
        tags: dict[str, object] = {"phase": self.phase}
        if self.sample is not None:
            tags["sample"] = self.sample
        return tags

    def _blank(self, kind: EntryKind) -> LedgerEntry:
        return LedgerEntry(
            run_id=self.context.run_id,
            alert_id=self.alert.id,
            strategy=self.identity.strategy,
            model=self.identity.model,
            prompt_template_version=self.identity.template_version,
            step=len(self.steps),
            kind=kind,
            timestamp=self._wall(),
            data=self._tags(),
        )

    def _write(self, entry: LedgerEntry) -> None:
        self.context.ledger.append(sanitize_entry(entry))


def _window(step: InvestigationStep) -> list[str] | None:
    window = step.result.window
    return None if window is None else [window.start.isoformat(), window.end.isoformat()]
