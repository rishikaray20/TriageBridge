"""OllamaChatModel and JsonHttp against a scripted httpx.MockTransport (no network)."""

from __future__ import annotations

import json

import httpx
import pytest
from structlog.testing import capture_logs

from tests.unit.adapters.llm_fixtures import (
    DIGEST,
    MODEL,
    FakeClock,
    ScriptedServer,
    SleepRecorder,
    ollama_model,
    ollama_reply,
)
from triagebench.adapters.llm.base import (
    UNPARSED_ARGUMENTS_KEY,
    RetryPolicy,
    Timing,
    normalise_arguments,
    stable_call_id,
)
from triagebench.adapters.llm.http import JsonHttp
from triagebench.adapters.llm.ollama import OllamaChatModel
from triagebench.domain.errors import (
    ConfigurationError,
    ExternalServiceError,
    InvariantViolationError,
)
from triagebench.domain.llm import ChatMessage, GenerationParams, ToolCall, ToolSpec

pytestmark = pytest.mark.unit

TOOL = ToolSpec("count_events", "Count events", {"type": "object", "properties": {}})
USER = [ChatMessage.user("secret alert text")]


def test_plain_completion_maps_fields_and_request() -> None:
    server = ScriptedServer([ollama_reply("hello")])
    model = ollama_model(server)
    response = model.complete(USER, params=GenerationParams(seed=5, top_p=0.9, think=True))
    assert (response.content, response.prompt_tokens, response.completion_tokens) == (
        "hello",
        159,
        14,
    )
    assert response.model_digest == DIGEST
    assert response.seed == 5
    assert response.latency_seconds == pytest.approx(0.25)
    assert not response.cached
    body = server.bodies()[0]
    assert server.requests[0].url.path == "/api/chat"
    assert body["model"] == MODEL
    assert body["stream"] is False
    assert body["think"] is True
    assert body["options"] == {
        "temperature": 0.0,
        "seed": 5,
        "num_ctx": 8192,
        "num_predict": 1024,
        "top_p": 0.9,
    }
    assert "tools" not in body
    assert "format" not in body


def test_defaults_apply_without_params_and_top_p_is_omitted() -> None:
    server = ScriptedServer([ollama_reply("x")])
    defaults = GenerationParams(seed=3, num_ctx=2048, max_tokens=32)
    ollama_model(server, defaults=defaults).complete(USER)
    options = server.bodies()[0]["options"]
    assert options == {"temperature": 0.0, "seed": 3, "num_ctx": 2048, "num_predict": 32}


def test_tool_calls_with_object_and_string_arguments() -> None:
    calls = [
        {"id": "call_70kmr4ck", "function": {"index": 0, "name": "a", "arguments": {"x": 1}}},
        {"function": {"name": "b", "arguments": '{"y": [1, 2]}'}},
        {"function": {"name": "c", "arguments": "not json"}},
    ]
    server = ScriptedServer([ollama_reply("", calls)])
    response = ollama_model(server).complete(USER, tools=[TOOL])
    first, second, third = response.tool_calls
    assert (first.name, dict(first.arguments), first.call_id) == ("a", {"x": 1}, "call_70kmr4ck")
    assert second.arguments["y"] == (1, 2)
    assert second.call_id == stable_call_id(1, "b", {"y": [1, 2]})
    assert dict(third.arguments) == {UNPARSED_ARGUMENTS_KEY: "not json"}
    tools = server.bodies()[0]["tools"]
    assert tools == [
        {
            "type": "function",
            "function": {
                "name": "count_events",
                "description": "Count events",
                "parameters": {"type": "object", "properties": {}},
            },
        }
    ]


def test_generated_call_ids_are_stable() -> None:
    calls = [{"function": {"name": "b", "arguments": {"y": 1}}}]
    first = ollama_model(ScriptedServer([ollama_reply("", calls)])).complete(USER)
    second = ollama_model(ScriptedServer([ollama_reply("", calls)])).complete(USER)
    assert first.tool_calls[0].call_id == second.tool_calls[0].call_id
    assert first.tool_calls[0].call_id.startswith("call_0_")


def test_structured_output_sends_format_schema() -> None:
    schema = {"type": "object", "properties": {"prime": {"type": "boolean"}}}
    server = ScriptedServer([ollama_reply('{"prime": true}')])
    response = ollama_model(server).complete(USER, response_schema=schema)
    assert json.loads(response.content) == {"prime": True}
    assert server.bodies()[0]["format"] == schema


def test_conversation_with_tool_messages_is_encoded() -> None:
    call = ToolCall("count_events", {"host": "web"}, "call_1")
    messages = [
        ChatMessage.system("sys"),
        ChatMessage.assistant("", (call,)),
        ChatMessage.tool("count_events", "[step 1] HIT", "call_1"),
        ChatMessage.tool("count_events", "[step 2] HIT"),
    ]
    server = ScriptedServer([ollama_reply("done")])
    ollama_model(server).complete(messages)
    encoded = server.bodies()[0]["messages"]
    assert encoded == [
        {"role": "system", "content": "sys"},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {
                    "id": "call_1",
                    "function": {"index": 0, "name": "count_events", "arguments": {"host": "web"}},
                }
            ],
        },
        {
            "role": "tool",
            "content": "[step 1] HIT",
            "tool_name": "count_events",
            "tool_call_id": "call_1",
        },
        {"role": "tool", "content": "[step 2] HIT", "tool_name": "count_events"},
    ]


def test_missing_counts_default_to_zero() -> None:
    reply = httpx.Response(200, json={"message": {"role": "assistant", "content": None}})
    response = ollama_model(ScriptedServer([reply])).complete(USER)
    assert (response.content, response.prompt_tokens, response.completion_tokens) == ("", 0, 0)


def test_retries_503_and_connect_error_with_backoff_then_succeeds() -> None:
    sleeps = SleepRecorder()
    server = ScriptedServer(
        [
            httpx.Response(503, text="busy"),
            httpx.ConnectError("refused"),
            httpx.ConnectTimeout("no route"),
            ollama_reply("ok"),
        ]
    )
    model = ollama_model(server, RetryPolicy(30.0, 3, 2.0), Timing(sleeps, FakeClock()))
    assert model.complete(USER).content == "ok"
    assert sleeps.delays == [2.0, 4.0, 8.0]
    assert len(server.requests) == 4


def test_read_timeouts_are_not_retried() -> None:
    sleeps = SleepRecorder()
    server = ScriptedServer([httpx.ReadTimeout("slow"), ollama_reply("late")])
    model = ollama_model(server, RetryPolicy(30.0, 3, 2.0), Timing(sleeps, FakeClock()))
    with pytest.raises(ExternalServiceError, match="not retried"):
        model.complete(USER)
    assert len(server.requests) == 1
    assert sleeps.delays == []


def test_exhausted_retries_raise_external_service_error() -> None:
    sleeps = SleepRecorder()
    server = ScriptedServer([httpx.Response(500, text="boom")] * 3)
    model = ollama_model(server, RetryPolicy(30.0, 2, 0.5), Timing(sleeps, FakeClock()))
    with pytest.raises(ExternalServiceError, match="after 3 attempts: HTTP 500: boom"):
        model.complete(USER)
    assert sleeps.delays == [0.5, 1.0]


def test_client_errors_are_not_retried() -> None:
    sleeps = SleepRecorder()
    server = ScriptedServer([httpx.Response(400, json={"error": "bad format"})])
    model = ollama_model(server, timing=Timing(sleeps, FakeClock()))
    with pytest.raises(ExternalServiceError, match="HTTP 400"):
        model.complete(USER)
    assert sleeps.delays == []
    assert len(server.requests) == 1


def test_unexpected_shapes_and_non_json_bodies_are_external_errors() -> None:
    model = ollama_model(ScriptedServer([httpx.Response(200, json={"nope": 1})]))
    with pytest.raises(ExternalServiceError, match="unexpected shape"):
        model.complete(USER)
    model = ollama_model(ScriptedServer([httpx.Response(200, text="<html>")]))
    with pytest.raises(ExternalServiceError, match="not JSON"):
        model.complete(USER)


def test_digest_is_resolved_once_and_matches_latest_alias() -> None:
    lookups: list[str] = []

    class CountingServer(ScriptedServer):
        def __call__(self, request: httpx.Request) -> httpx.Response:
            lookups.append(request.url.path)
            return super().__call__(request)

    server = CountingServer([ollama_reply("a"), ollama_reply("b")])
    model = ollama_model(server)
    model.complete(USER)
    model.complete(USER)
    assert lookups.count("/api/tags") == 1
    aliased = ScriptedServer(tags=[{"name": "llama3.2:latest", "model": "x", "digest": "d1"}])
    client = httpx.Client(base_url="http://o", transport=httpx.MockTransport(aliased))
    latest = OllamaChatModel("llama3.2", JsonHttp(client, RetryPolicy(), "t"))
    assert latest.model_digest() == "d1"


def test_unpulled_model_is_a_configuration_error() -> None:
    server = ScriptedServer(tags=[{"name": "qwen3:4b", "digest": "d"}])
    with pytest.raises(ConfigurationError, match=r"not pulled \(available: qwen3:4b\)"):
        ollama_model(server).complete(USER)


def test_message_content_is_never_logged() -> None:
    server = ScriptedServer([httpx.Response(503), ollama_reply("model secret reply")])
    with capture_logs() as logs:
        ollama_model(server).complete(USER)
    text = json.dumps(logs)
    assert "secret" not in text
    assert any(entry["event"] == "llm_completion" for entry in logs)


def test_repr_and_close() -> None:
    model = ollama_model(ScriptedServer())
    assert repr(model).startswith("OllamaChatModel(model_id='llama3.2:3b'")
    assert model.model_id == MODEL
    assert model.default_params == GenerationParams()
    model.close()


def test_invalid_construction() -> None:
    with pytest.raises(InvariantViolationError):
        RetryPolicy(0, 1, 1)
    with pytest.raises(ConfigurationError):
        OllamaChatModel(" ", JsonHttp(httpx.Client(), RetryPolicy(), "t"))


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (None, {}),
        ("", {}),
        ("[1]", {UNPARSED_ARGUMENTS_KEY: "[1]"}),
        ([1, 2], {UNPARSED_ARGUMENTS_KEY: "[1,2]"}),
        ({"a": 1}, {"a": 1}),
    ],
)
def test_normalise_arguments(raw: object, expected: dict[str, object]) -> None:
    assert dict(normalise_arguments(raw)) == expected
