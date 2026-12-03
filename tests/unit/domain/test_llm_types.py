from __future__ import annotations

import pytest

from triagebench.domain.errors import InvariantViolationError
from triagebench.domain.llm import (
    ChatMessage,
    GenerationParams,
    ModelResponse,
    Role,
    ToolCall,
    ToolSpec,
)

pytestmark = pytest.mark.unit


def test_tool_call_freezes_arguments_and_needs_a_name() -> None:
    call = ToolCall("search_events", {"host": "web-1", "terms": ["a"]})
    assert call.arguments["terms"] == ("a",)
    with pytest.raises(TypeError):
        call.arguments["host"] = "x"  # type: ignore[index]
    with pytest.raises(InvariantViolationError):
        ToolCall(" ")


def test_message_factories_and_invariants() -> None:
    call = ToolCall("t")
    assert ChatMessage.system("s").role is Role.SYSTEM
    assert ChatMessage.user("u").role is Role.USER
    assert ChatMessage.assistant("a", (call,)).tool_calls == (call,)
    tool = ChatMessage.tool("t", "result", "c1")
    assert (tool.role, tool.tool_name, tool.tool_call_id) == (Role.TOOL, "t", "c1")
    with pytest.raises(InvariantViolationError):
        ChatMessage(Role.USER, "x", tool_calls=(call,))
    with pytest.raises(InvariantViolationError):
        ChatMessage(Role.TOOL, "x")


def test_tool_spec_requires_name_and_description() -> None:
    spec = ToolSpec("t", "does things", {"type": "object", "properties": {}})
    assert spec.parameters["type"] == "object"
    with pytest.raises(InvariantViolationError):
        ToolSpec("t", " ")


@pytest.mark.parametrize(
    "kwargs",
    [
        {"temperature": -0.1},
        {"temperature": 2.5},
        {"num_ctx": 0},
        {"max_tokens": 0},
        {"top_p": 0.0},
    ],
)
def test_generation_params_validate_ranges(kwargs: dict[str, float]) -> None:
    with pytest.raises(InvariantViolationError):
        GenerationParams(**kwargs)  # type: ignore[arg-type]


def test_with_seed_keeps_other_params() -> None:
    params = GenerationParams(temperature=0.7, seed=1, num_ctx=4096, max_tokens=99, top_p=0.9)
    reseeded = params.with_seed(7)
    assert reseeded.seed == 7
    assert (reseeded.temperature, reseeded.num_ctx, reseeded.max_tokens) == (0.7, 4096, 99)


def test_model_response_accounting() -> None:
    call = ToolCall("t")
    response = ModelResponse("hi", (call,), 10, 5, 0.5, "m", "sha256:x", 3)
    assert response.total_tokens == 15
    assert response.as_message() == ChatMessage.assistant("hi", (call,))
    with pytest.raises(InvariantViolationError):
        ModelResponse("", (), -1, 0, 0.0, "m", "d", 0)
