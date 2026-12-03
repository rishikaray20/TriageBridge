"""A scripted `ChatModel` fake for strategy tests (honours `tests/contracts/llm.py`)."""

from __future__ import annotations

import hashlib
import json
from collections import deque
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field

from triagebench.domain.llm import ChatMessage, GenerationParams, ModelResponse, ToolCall, ToolSpec

DEFAULT_DECISION = json.dumps(
    {"decision": "escalate", "rationale": "default fake reply", "evidence_steps": []}
)


@dataclass(frozen=True)
class FakeReply:
    """One scripted reply: text and/or tool calls, with token accounting."""

    content: str = ""
    tool_calls: tuple[ToolCall, ...] = ()
    prompt_tokens: int = 10
    completion_tokens: int = 5
    cached: bool = False


@dataclass(frozen=True)
class FakeRequest:
    """What the fake was asked."""

    messages: tuple[ChatMessage, ...]
    tools: tuple[ToolSpec, ...]
    response_schema: Mapping[str, object] | None
    params: GenerationParams


type Step = FakeReply | str | ToolCall | Exception


def call(name: str, **arguments: object) -> ToolCall:
    """A tool call without id (the fake assigns one)."""
    return ToolCall(name, arguments)


def decision(
    verdict: str = "dismiss",
    rationale: str = "routine activity",
    evidence: Sequence[int] = (),
    benign: Sequence[int] = (),
) -> str:
    """A valid decision JSON string."""
    return json.dumps(
        {
            "decision": verdict,
            "rationale": rationale,
            "evidence_steps": list(evidence),
            "benign_evidence_steps": list(benign),
        }
    )


@dataclass
class FakeChatModel:
    """Replays a script; records every request.

    Script items: a `str` is a text reply, a `ToolCall` a reply with that one call, a
    `FakeReply` full control, an `Exception` is raised. When the script is exhausted the
    fake calls the first offered tool, or answers with an ESCALATE decision.
    """

    script: Iterable[Step] = ()
    name: str = "fake-model"
    default_params: GenerationParams = field(default_factory=GenerationParams)
    requests: list[FakeRequest] = field(default_factory=list)
    _queue: deque[Step] = field(init=False)
    _calls: int = field(default=0, init=False)

    def __post_init__(self) -> None:
        """Queue the script."""
        self._queue = deque(self.script)

    @property
    def model_id(self) -> str:
        """The fake's model name."""
        return self.name

    def model_digest(self) -> str:
        """A stable digest derived from the name."""
        return hashlib.sha256(self.name.encode()).hexdigest()

    @property
    def remaining(self) -> int:
        """Unused script items."""
        return len(self._queue)

    def complete(
        self,
        messages: Sequence[ChatMessage],
        tools: Sequence[ToolSpec] | None = None,
        response_schema: Mapping[str, object] | None = None,
        params: GenerationParams | None = None,
    ) -> ModelResponse:
        """Return the next scripted reply."""
        used = params or self.default_params
        self.requests.append(
            FakeRequest(tuple(messages), tuple(tools or ()), response_schema, used)
        )
        step = self._queue.popleft() if self._queue else self._default(tools)
        if isinstance(step, Exception):
            raise step
        reply = _as_reply(step)
        return ModelResponse(
            content=reply.content,
            tool_calls=tuple(self._identify(c) for c in reply.tool_calls),
            prompt_tokens=reply.prompt_tokens,
            completion_tokens=reply.completion_tokens,
            latency_seconds=0.01,
            model_id=self.name,
            model_digest=self.model_digest(),
            seed=used.seed,
            cached=reply.cached,
        )

    def _default(self, tools: Sequence[ToolSpec] | None) -> Step:
        if tools:
            return ToolCall(tools[0].name, {})
        return DEFAULT_DECISION

    def _identify(self, tool_call: ToolCall) -> ToolCall:
        self._calls += 1
        if tool_call.call_id:
            return tool_call
        return ToolCall(tool_call.name, tool_call.arguments, f"call-{self._calls}")


def _as_reply(step: FakeReply | str | ToolCall) -> FakeReply:
    if isinstance(step, FakeReply):
        return step
    if isinstance(step, ToolCall):
        return FakeReply(tool_calls=(step,))
    return FakeReply(content=step)
