"""Chat-model messages, tool calls, generation parameters and responses (provider-neutral).

These types are what strategies exchange with any `ChatModel` adapter. They hold plain,
JSON-compatible data so that responses can be cached and written to the ledger unchanged.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum

from triagebench.domain.errors import InvariantViolationError
from triagebench.domain.frozen import FrozenJson, freeze_mapping


class Role(StrEnum):
    """Author of a chat message."""

    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"
    TOOL = "tool"


@dataclass(frozen=True, slots=True)
class ToolCall:
    """A model's request to run one tool with JSON arguments."""

    name: str
    # Any JSON object the model produced; __post_init__ stores a deep-frozen copy.
    arguments: Mapping[str, object] = field(default_factory=dict)
    call_id: str = ""

    def __post_init__(self) -> None:
        """Require a tool name and freeze the arguments."""
        if not self.name.strip():
            raise InvariantViolationError("ToolCall.name must be non-empty")
        object.__setattr__(self, "arguments", freeze_mapping(self.arguments))


@dataclass(frozen=True, slots=True)
class ChatMessage:
    """One message of a conversation.

    Assistant messages may carry tool calls; tool messages answer one call and name the tool.
    """

    role: Role
    content: str = ""
    tool_calls: tuple[ToolCall, ...] = ()
    tool_name: str = ""
    tool_call_id: str = ""

    def __post_init__(self) -> None:
        """Only assistants call tools; tool messages name their tool."""
        if self.tool_calls and self.role is not Role.ASSISTANT:
            raise InvariantViolationError("only assistant messages may carry tool calls")
        if self.role is Role.TOOL and not self.tool_name.strip():
            raise InvariantViolationError("a tool message must name its tool")
        object.__setattr__(self, "tool_calls", tuple(self.tool_calls))

    @classmethod
    def system(cls, content: str) -> ChatMessage:
        """Build a system message."""
        return cls(Role.SYSTEM, content)

    @classmethod
    def user(cls, content: str) -> ChatMessage:
        """Build a user message."""
        return cls(Role.USER, content)

    @classmethod
    def assistant(cls, content: str, tool_calls: tuple[ToolCall, ...] = ()) -> ChatMessage:
        """Build an assistant message."""
        return cls(Role.ASSISTANT, content, tool_calls)

    @classmethod
    def tool(cls, name: str, content: str, call_id: str = "") -> ChatMessage:
        """Build a tool-result message."""
        return cls(Role.TOOL, content, tool_name=name, tool_call_id=call_id)


@dataclass(frozen=True, slots=True)
class ToolSpec:
    """A tool offered to the model: name, description and JSON Schema of its arguments."""

    name: str
    description: str
    # A JSON Schema object (as produced by pydantic's model_json_schema at the edge).
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        """Require a name and description and freeze the schema."""
        if not self.name.strip() or not self.description.strip():
            raise InvariantViolationError("ToolSpec needs a name and a description")
        object.__setattr__(self, "parameters", freeze_mapping(self.parameters))


@dataclass(frozen=True, slots=True)
class GenerationParams:
    """Sampling and context options sent with every request."""

    temperature: float = 0.0
    seed: int = 0
    num_ctx: int = 8192
    max_tokens: int = 1024
    top_p: float | None = None
    # Ask reasoning models to skip a separate thinking phase (ignored by others).
    think: bool = False

    def __post_init__(self) -> None:
        """Validate ranges."""
        if not 0.0 <= self.temperature <= 2.0:  # noqa: PLR2004 - documented provider range
            msg = f"temperature must be in [0, 2], got {self.temperature}"
            raise InvariantViolationError(msg)
        if self.num_ctx <= 0 or self.max_tokens <= 0:
            raise InvariantViolationError("num_ctx and max_tokens must be positive")
        if self.top_p is not None and not 0.0 < self.top_p <= 1.0:
            msg = f"top_p must be in (0, 1], got {self.top_p}"
            raise InvariantViolationError(msg)

    def with_seed(self, seed: int) -> GenerationParams:
        """Return a copy with another seed (self-consistency samples)."""
        return GenerationParams(
            self.temperature, seed, self.num_ctx, self.max_tokens, self.top_p, self.think
        )


@dataclass(frozen=True, slots=True)
class ModelResponse:
    """A model's reply with accounting data for the ledger."""

    content: str
    tool_calls: tuple[ToolCall, ...]
    prompt_tokens: int
    completion_tokens: int
    latency_seconds: float
    model_id: str
    model_digest: str
    seed: int
    cached: bool = False

    def __post_init__(self) -> None:
        """Counts and latency cannot be negative."""
        if min(self.prompt_tokens, self.completion_tokens) < 0 or self.latency_seconds < 0:
            raise InvariantViolationError("token counts and latency must be >= 0")
        object.__setattr__(self, "tool_calls", tuple(self.tool_calls))

    @property
    def total_tokens(self) -> int:
        """Prompt plus completion tokens."""
        return self.prompt_tokens + self.completion_tokens

    def as_message(self) -> ChatMessage:
        """The assistant message to append to the conversation."""
        return ChatMessage.assistant(self.content, self.tool_calls)


type JsonSchema = Mapping[str, FrozenJson]
