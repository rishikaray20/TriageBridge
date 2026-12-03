"""Shared pieces of the chat-model adapters: digesting protocol, timing, tool-call helpers."""

from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Protocol

from pydantic import BaseModel, ValidationError

from triagebench.domain.errors import ExternalServiceError, InvariantViolationError
from triagebench.domain.frozen import thaw
from triagebench.domain.llm import GenerationParams, ToolCall
from triagebench.ports.llm import ChatModel

UNPARSED_ARGUMENTS_KEY = "__unparsed_arguments__"
"""Key under which tool-call arguments that are not a JSON object are kept verbatim.

A model that emits broken arguments is a model failure, not a backend failure: the strategy's
argument validation rejects the unknown key and records the step as invalid (failures are
data). The adapter therefore never raises for malformed arguments.
"""


class DigestingChatModel(ChatModel, Protocol):
    """A `ChatModel` that can name its exact weights and its default options.

    The cache needs both before calling the model: the digest and the effective parameters are
    part of the cache key.
    """

    @property
    def default_params(self) -> GenerationParams:
        """The parameters used when `complete` is called with `params=None`."""
        ...

    def model_digest(self) -> str:
        """A stable identifier of the weights behind `model_id` (resolved once, then cached)."""
        ...


@dataclass(frozen=True, slots=True)
class Timing:
    """Injected time functions, so tests neither sleep nor depend on the wall clock."""

    sleep: Callable[[float], None] = field(default=time.sleep)
    clock: Callable[[], float] = field(default=time.monotonic)


@dataclass(frozen=True, slots=True)
class RetryPolicy:
    """Timeout and bounded exponential backoff for one backend."""

    timeout_seconds: float = 600.0
    max_retries: int = 3
    backoff_seconds: float = 2.0

    def __post_init__(self) -> None:
        """Validate ranges."""
        if self.timeout_seconds <= 0 or self.backoff_seconds <= 0 or self.max_retries < 0:
            raise InvariantViolationError("timeout and backoff must be > 0, max_retries >= 0")

    def delay(self, retry_index: int) -> float:
        """Seconds to wait before retry number `retry_index` (0-based): backoff * 2**index."""
        return float(self.backoff_seconds * 2**retry_index)


def canonical_json(value: object) -> str:
    """Serialise JSON-compatible (possibly frozen) data deterministically."""
    return json.dumps(thaw(value), sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def sha256_hex(text: str) -> str:
    """SHA-256 of a UTF-8 string, as lowercase hex."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def normalise_arguments(raw: object) -> Mapping[str, object]:
    """Turn tool-call arguments given as an object or a JSON string into a mapping.

    Anything that is not (or does not decode to) a JSON object is kept verbatim under
    `UNPARSED_ARGUMENTS_KEY`.
    """
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return {}
    decoded = _decode(raw) if isinstance(raw, str) else raw
    if isinstance(decoded, Mapping):
        return {str(key): value for key, value in decoded.items()}
    verbatim = raw if isinstance(raw, str) else canonical_json(raw)
    return {UNPARSED_ARGUMENTS_KEY: verbatim}


def _decode(text: str) -> object:
    try:
        return json.loads(text)
    except ValueError:
        return None


def stable_call_id(index: int, name: str, arguments: Mapping[str, object]) -> str:
    """A deterministic call id for backends that do not return one."""
    digest = sha256_hex(f"{index}:{name}:{canonical_json(arguments)}")
    return f"call_{index}_{digest[:12]}"


def make_tool_call(index: int, name: str, raw_arguments: object, call_id: str | None) -> ToolCall:
    """Build a `ToolCall` with normalised arguments and a guaranteed call id."""
    arguments = normalise_arguments(raw_arguments)
    return ToolCall(name, arguments, call_id or stable_call_id(index, name, arguments))


def parse_payload[M: BaseModel](model: type[M], payload: object, what: str) -> M:
    """Validate a backend reply against a pydantic edge model.

    Raises:
        ExternalServiceError: If the reply does not have the expected shape.
    """
    try:
        return model.model_validate(payload)
    except ValidationError as error:
        msg = f"{what} returned an unexpected shape ({error.error_count()} errors)"
        raise ExternalServiceError(msg) from None
