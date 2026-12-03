"""Behaviour every `ChatModel` must show (adapters over mock backends, the cache, fakes).

Subclass `ChatModelContract` and provide a `chat_model` fixture. The backend behind the
model must answer with at least one tool call whenever tools are offered, and with text
otherwise.
"""

from __future__ import annotations

from triagebench.domain.llm import ChatMessage, GenerationParams, ModelResponse, ToolSpec
from triagebench.ports.llm import ChatModel

SEARCH_TOOL = ToolSpec(
    "search_logs",
    "Search telemetry around the alert time.",
    {"type": "object", "properties": {"q": {"type": "string"}}, "required": []},
)
DECISION_SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {"decision": {"type": "string", "enum": ["dismiss", "escalate"]}},
    "required": ["decision"],
}
CONVERSATION = (ChatMessage.system("You triage alerts."), ChatMessage.user("Alert 1"))


class ChatModelContract:
    """Subclass and provide a `chat_model` fixture."""

    def test_model_id_is_a_non_empty_name(self, chat_model: ChatModel) -> None:
        assert isinstance(chat_model.model_id, str)
        assert chat_model.model_id.strip()

    def test_plain_completion_reports_accounting(self, chat_model: ChatModel) -> None:
        params = GenerationParams(seed=7)
        response = chat_model.complete(CONVERSATION, params=params)
        assert isinstance(response, ModelResponse)
        assert response.model_id == chat_model.model_id
        assert response.model_digest
        assert response.seed == 7
        assert response.prompt_tokens >= 0
        assert response.completion_tokens >= 0
        assert response.latency_seconds >= 0

    def test_default_params_are_used_when_none_given(self, chat_model: ChatModel) -> None:
        response = chat_model.complete(CONVERSATION)
        assert isinstance(response, ModelResponse)

    def test_structured_output_request_is_accepted(self, chat_model: ChatModel) -> None:
        response = chat_model.complete(CONVERSATION, response_schema=DECISION_SCHEMA)
        assert isinstance(response.content, str)

    def test_tool_calls_are_named_and_identified(self, chat_model: ChatModel) -> None:
        response = chat_model.complete(CONVERSATION, tools=[SEARCH_TOOL])
        assert response.tool_calls
        for call in response.tool_calls:
            assert call.name == SEARCH_TOOL.name
            assert call.call_id
            assert isinstance(dict(call.arguments), dict)

    def test_a_tool_round_trip_can_continue(self, chat_model: ChatModel) -> None:
        first = chat_model.complete(CONVERSATION, tools=[SEARCH_TOOL])
        call = first.tool_calls[0]
        follow_up = (
            *CONVERSATION,
            first.as_message(),
            ChatMessage.tool(call.name, "[step 1] search_logs -> HIT 3 rows", call.call_id),
        )
        second = chat_model.complete(follow_up, response_schema=DECISION_SCHEMA)
        assert isinstance(second, ModelResponse)
