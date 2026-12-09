"""Experiment configurations, per-decision result records and environment captures.

An experiment expands into `RunConfig`s (strategy variant x model x seed x temperature).
Every triaged (config, alert) pair produces one `DecisionRecord`, the row of the results
store; reruns append a new attempt and the latest attempt counts (`latest_attempts`).
Records hold no ground truth: labels are joined only in `evaluation` (ADR 0009, 0018).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum

from triagebench.domain.errors import InvariantViolationError
from triagebench.domain.frozen import freeze_mapping, thaw
from triagebench.domain.time import ensure_utc
from triagebench.domain.triage import ForcedCause, TriageDecision

MAX_TEMPERATURE = 2.0


def canonical_hash(payload: object) -> str:
    """SHA-256 of the canonical JSON form (sorted keys, compact) of `payload`."""
    text = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class AlertSet(StrEnum):
    """Which frozen alert list an experiment runs on."""

    DEV_SAMPLE = "dev_sample"
    TEST_SAMPLE = "test_sample"


@dataclass(frozen=True, slots=True)
class RunConfig:
    """One configuration: a strategy (with parameter overrides) on one model and seed.

    `label` names the variant in ledgers and results (default: the strategy name);
    `config_id` is a short content hash, stable across machines and runs.
    """

    strategy: str
    model: str
    seed: int = 0
    temperature: float | None = None
    overrides: Mapping[str, object] = field(default_factory=dict)
    label: str = ""

    def __post_init__(self) -> None:
        """Require a strategy and model; freeze the overrides; default the label."""
        if not self.strategy.strip() or not self.model.strip():
            raise InvariantViolationError("RunConfig needs a strategy and a model")
        if self.temperature is not None and not 0.0 <= self.temperature <= MAX_TEMPERATURE:
            raise InvariantViolationError("temperature must be in [0, 2]")
        object.__setattr__(self, "overrides", freeze_mapping(self.overrides))
        if not self.label.strip():
            object.__setattr__(self, "label", self.strategy)

    def to_canonical_dict(self) -> dict[str, object]:
        """Plain form used for hashing and storage."""
        return {
            "strategy": self.strategy,
            "model": self.model,
            "seed": self.seed,
            "temperature": self.temperature,
            "overrides": thaw(self.overrides),
            "label": self.label,
        }

    @property
    def config_id(self) -> str:
        """First 16 hex characters of the canonical hash."""
        return canonical_hash(self.to_canonical_dict())[:16]


@dataclass(frozen=True, slots=True)
class DecisionRecord:
    """One triage decision of one configuration on one alert (a results-store row)."""

    experiment_id: str
    config_id: str
    config_label: str
    alert_id: str
    scenario_id: str
    strategy: str
    model: str
    seed: int
    decision: TriageDecision
    completed_at: datetime
    temperature: float | None = None
    forced: bool = False
    forced_cause: ForcedCause | None = None
    # True if the evidence gate blocked at least one proposed DISMISS for this alert.
    gate_triggered: bool = False
    steps: int = 0
    tool_calls: int = 0
    tool_errors: int = 0
    argument_repairs: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    seconds: float = 0.0
    parse_failures: int = 0
    score: float | None = None
    run_id: str = ""
    ledger_path: str = ""
    attempt: int = 1
    # True if a test-split run went ahead although its environment differed from the test
    # lock (ADR 0019): reports must mark such results as post-hoc.
    post_hoc: bool = False

    def __post_init__(self) -> None:
        """Ids present, counts non-negative, forced <=> cause, UTC timestamp."""
        if not all(s.strip() for s in (self.experiment_id, self.config_id, self.alert_id)):
            raise InvariantViolationError("DecisionRecord needs experiment, config and alert ids")
        counts = (
            self.steps,
            self.tool_calls,
            self.tool_errors,
            self.argument_repairs,
            self.prompt_tokens,
            self.completion_tokens,
            self.parse_failures,
        )
        if min(counts) < 0 or self.seconds < 0 or self.attempt < 1:
            raise InvariantViolationError("DecisionRecord counts must be >= 0, attempt >= 1")
        if self.forced != (self.forced_cause is not None):
            raise InvariantViolationError("forced_cause is set exactly when forced is true")
        if self.forced and self.decision is not TriageDecision.ESCALATE:
            raise InvariantViolationError("a forced decision must be ESCALATE")
        completed = ensure_utc(self.completed_at, field="completed_at")
        object.__setattr__(self, "completed_at", completed)

    @property
    def key(self) -> tuple[str, str, str]:
        """(experiment, config, alert): one logical decision; attempts share it."""
        return (self.experiment_id, self.config_id, self.alert_id)

    @property
    def retryable(self) -> bool:
        """Infrastructure failures are re-run instead of scored (ADR 0017)."""
        return self.forced_cause is ForcedCause.INFRASTRUCTURE


def latest_attempts(records: Iterable[DecisionRecord]) -> tuple[DecisionRecord, ...]:
    """The highest attempt per key, in key order."""
    best: dict[tuple[str, str, str], DecisionRecord] = {}
    for record in records:
        current = best.get(record.key)
        if current is None or record.attempt > current.attempt:
            best[record.key] = record
    return tuple(best[key] for key in sorted(best))


@dataclass(frozen=True, slots=True)
class EnvironmentCapture:
    """What a run depended on, so any result can be traced and reproduced.

    `prompt_templates` maps `name@vN` to the SHA-256 of the template file; `config_hashes`
    maps config file names (strategies, checklists, models, default) to their SHA-256.
    """

    captured_at: datetime
    git_sha: str
    git_dirty: bool
    uv_lock_sha256: str
    split_hash: str
    model_digests: Mapping[str, str] = field(default_factory=dict)
    prompt_templates: Mapping[str, str] = field(default_factory=dict)
    config_hashes: Mapping[str, str] = field(default_factory=dict)
    python: str = ""
    platform: str = ""
    hardware: str = ""

    def __post_init__(self) -> None:
        """Normalise time; freeze the mappings."""
        object.__setattr__(self, "captured_at", ensure_utc(self.captured_at, field="captured_at"))
        for name in ("model_digests", "prompt_templates", "config_hashes"):
            object.__setattr__(self, name, freeze_mapping(getattr(self, name)))

    def to_dict(self) -> dict[str, object]:
        """Plain JSON-compatible form."""
        return {
            "captured_at": self.captured_at.isoformat(),
            "git_sha": self.git_sha,
            "git_dirty": self.git_dirty,
            "uv_lock_sha256": self.uv_lock_sha256,
            "split_hash": self.split_hash,
            "model_digests": thaw(self.model_digests),
            "prompt_templates": thaw(self.prompt_templates),
            "config_hashes": thaw(self.config_hashes),
            "python": self.python,
            "platform": self.platform,
            "hardware": self.hardware,
        }

    def response_fingerprint(self, model: str) -> str:
        """Hash of what shapes a model's messages and replies for `model` (ADR 0021).

        Prompt templates, config files (including the `toolset` hash of tool schemas and
        descriptions when captured) and the model digest. Two runs with equal fingerprints
        send identical requests for the same config and alert, so the second is served by
        the response cache. The git SHA is excluded: most commits do not change requests.
        """
        return canonical_hash(
            {
                "prompts": thaw(self.prompt_templates),
                "configs": thaw(self.config_hashes),
                "model_digest": self.model_digests.get(model, ""),
            }
        )

    def reproducibility_key(self) -> str:
        """Hash of everything that must not change between a test lock and a test run.

        Excludes the capture time, platform strings and hardware description.
        """
        body = self.to_dict()
        for volatile in ("captured_at", "python", "platform", "hardware", "git_dirty"):
            del body[volatile]
        return canonical_hash(body)
