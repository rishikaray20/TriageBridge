"""Investigation ledger entries with a SHA-256 hash chain (tamper evidence).

Each entry stores the hash of the previous entry of the same ledger file; the first entry
stores `GENESIS_HASH`. `entry_hash` is the SHA-256 of the entry's canonical JSON form without
`entry_hash` itself, so editing, deleting or reordering any entry breaks the chain.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime
from enum import StrEnum

from triagebench.domain.errors import InvariantViolationError
from triagebench.domain.frozen import freeze_mapping, thaw
from triagebench.domain.time import ensure_utc

GENESIS_HASH = "0" * 64


class EntryKind(StrEnum):
    """What a ledger entry records."""

    RUN_START = "run_start"
    MODEL_TURN = "model_turn"
    TOOL_CALL = "tool_call"
    PARSE_FAILURE = "parse_failure"
    GATE = "gate"
    CHALLENGE = "challenge"
    DECISION = "decision"


@dataclass(frozen=True, slots=True)
class LedgerEntry:
    """One append-only record of an investigation step."""

    run_id: str
    alert_id: str
    strategy: str
    model: str
    prompt_template_version: str
    step: int
    kind: EntryKind
    timestamp: datetime
    tool: str = ""
    # Tool arguments as JSON (frozen on construction).
    arguments: Mapping[str, object] = field(default_factory=dict)
    status: str = ""
    summary: str = ""
    prompt_tokens: int = 0
    completion_tokens: int = 0
    latency_seconds: float = 0.0
    decision: str = ""
    rationale: str = ""
    # Kind-specific structured data (gate requirements, verified sources, cited steps).
    data: Mapping[str, object] = field(default_factory=dict)
    prev_hash: str = ""
    entry_hash: str = ""

    def __post_init__(self) -> None:
        """Validate ids and counts; normalise time and freeze JSON payloads."""
        if not self.run_id.strip() or not self.strategy.strip():
            raise InvariantViolationError("LedgerEntry needs run_id and strategy")
        if self.step < 0 or min(self.prompt_tokens, self.completion_tokens) < 0:
            raise InvariantViolationError("step and token counts must be >= 0")
        object.__setattr__(self, "timestamp", ensure_utc(self.timestamp, field="timestamp"))
        object.__setattr__(self, "arguments", freeze_mapping(self.arguments))
        object.__setattr__(self, "data", freeze_mapping(self.data))

    def to_dict(self) -> dict[str, object]:
        """Plain JSON-compatible form (the JSONL line)."""
        return {
            "run_id": self.run_id,
            "alert_id": self.alert_id,
            "strategy": self.strategy,
            "model": self.model,
            "prompt_template_version": self.prompt_template_version,
            "step": self.step,
            "kind": str(self.kind),
            "timestamp": self.timestamp.isoformat(),
            "tool": self.tool,
            "arguments": thaw(self.arguments),
            "status": self.status,
            "summary": self.summary,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "latency_seconds": self.latency_seconds,
            "decision": self.decision,
            "rationale": self.rationale,
            "data": thaw(self.data),
            "prev_hash": self.prev_hash,
            "entry_hash": self.entry_hash,
        }

    def compute_hash(self) -> str:
        """SHA-256 over the canonical JSON of every field except `entry_hash`."""
        body = self.to_dict()
        del body["entry_hash"]
        canonical = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def chained(self, prev_hash: str) -> LedgerEntry:
        """Return this entry linked to `prev_hash`, with its own hash filled in."""
        linked = replace(self, prev_hash=prev_hash, entry_hash="")
        return replace(linked, entry_hash=linked.compute_hash())


@dataclass(frozen=True, slots=True)
class LedgerVerification:
    """Result of checking a ledger's hash chain."""

    location: str
    entries: int
    valid: bool
    first_bad_line: int | None = None
    reason: str = ""
