"""OpenAICompatibleChatModel against a scripted httpx.MockTransport (no network)."""

from __future__ import annotations

import json

import httpx
import pytest
from structlog.testing import capture_logs

from tests.unit.adapters.llm_fixtures import (
    MODEL,
    OPENAI_URL,
    SECRET,
    FakeClock,
    ScriptedServer,
    SleepRecorder,
    openai_model,
    openai_reply,
)
from triagebench.adapters.llm.base import RetryPolicy, Timing, sha256_hex
from triagebench.adapters.llm.http import JsonHttp
from triagebench.adapters.llm.openai_compatible import OpenAICompatibleChatModel
from triagebench.domain.errors import ConfigurationError, ExternalServiceError
from triagebench.domain.llm import ChatMessage, GenerationParams, ToolCall, ToolSpec

pytestmark = pytest.mark.unit

TOOL = ToolSpec("count_events", "Count events", {"type": "object"})
USER = [ChatMessage.user("hello")]


def test_request_shape_auth_and_response_mapping() -> None:
    server = ScriptedServer([openai_reply("hi")])
    model = openai_model(server)
    response = model.complete(USER, params=GenerationParams(seed=9, top_p=0.5, max_tokens=64))
    request = server.requests[0]
    assert str(request.url) == f"{OPENAI_URL}/chat/completions"
    assert request.headers["authorization"] == f"Bearer {SECRET}"
    body = server.bodies()[0]
    assert body == {
        "model": MODEL,
        "messages": [{"role": "user", "content": "hello"}],
        "stream": False,
        "temperature": 0.0,
        "seed": 9,
        "max_tokens": 64,
        "top_p": 0.5,
    }
    assert (response.content, response.prompt_tokens, response.completion_tokens) == ("hi", 21, 7)
    assert response.seed == 9
    assert response.model_digest == model.model_digest()


def test_no_key_means_no_authorization_header() -> None:
    server = ScriptedServer([openai_reply("hi")])
    openai_model(server, environ={}).complete(USER)
    assert "authorization" not in server.requests[0].headers


def test_tool_calls_with_string_and_object_arguments() -> None:
    calls = [
        {"id": "a1", "type": "function", "function": {"name": "f", "arguments": '{"k": "v"}'}},
        {"type": "function", "function": {"name": "g", "arguments": {"n": 2}}},
    ]
    server = ScriptedServer([openai_reply(None, calls)])
    response = openai_model(server).complete(USER, tools=[TOOL])
    first, second = response.tool_calls
    assert (first.call_id, dict(first.arguments)) == ("a1", {"k": "v"})
    assert dict(second.arguments) == {"n": 2}
    assert second.call_id.startswith("call_1_")
    assert response.content == ""
    assert server.bodies()[0]["tools"] == [
        {
            "type": "function",
            "function": {
                "name": "count_events",
                "description": "Count events",
                "parameters": {"type": "object"},
            },
        }
    ]


def test_structured_output_uses_json_schema_response_format() -> None:
    schema = {"type": "object", "properties": {"d": {"type": "string"}}}
    server = ScriptedServer([openai_reply('{"d": "x"}')])
    openai_model(server).complete(USER, response_schema=schema)
    assert server.bodies()[0]["response_format"] == {
        "type": "json_schema",
        "json_schema": {"name": "response", "schema": schema},
    }


def test_tool_conversation_encoding() -> None:
    call = ToolCall("f", {"b": 2, "a": 1}, "id1")
    messages = [ChatMessage.assistant("", (call,)), ChatMessage.tool("f", "[step 1] HIT", "id1")]
    server = ScriptedServer([openai_reply("ok")])
    openai_model(server).complete(messages)
    assert server.bodies()[0]["messages"] == [
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {
                    "id": "id1",
                    "type": "function",
                    "function": {"name": "f", "arguments": '{"a":1,"b":2}'},
                }
            ],
        },
        {"role": "tool", "content": "[step 1] HIT", "tool_call_id": "id1"},
    ]


def test_digest_includes_system_fingerprint_when_present() -> None:
    server = ScriptedServer([openai_reply("a", system_fingerprint="fp_1"), openai_reply("b")])
    model = openai_model(server)
    with_fp = model.complete(USER)
    without = model.complete(USER)
    base = sha256_hex(f"{OPENAI_URL}/\n{MODEL}")
    assert model.model_digest() == base
    assert without.model_digest == base
    assert with_fp.model_digest == sha256_hex(f"{OPENAI_URL}/\n{MODEL}\nfp_1")


def test_missing_usage_defaults_to_zero() -> None:
    body = {"choices": [{"message": {"content": "x"}}]}
    response = openai_model(ScriptedServer([httpx.Response(200, json=body)])).complete(USER)
    assert (response.prompt_tokens, response.completion_tokens) == (0, 0)


def test_retries_then_success_and_exhaustion() -> None:
    sleeps = SleepRecorder()
    timing = Timing(sleeps, FakeClock())
    server = ScriptedServer([httpx.ConnectError("refused"), openai_reply("ok")])
    assert openai_model(server, timing=timing).complete(USER).content == "ok"
    assert sleeps.delays == [2.0]
    failing = ScriptedServer([httpx.Response(502)] * 2)
    model = openai_model(failing, policy=RetryPolicy(5.0, 1, 1.0), timing=timing)
    with pytest.raises(ExternalServiceError, match="after 2 attempts"):
        model.complete(USER)


def test_4xx_is_not_retried() -> None:
    server = ScriptedServer([httpx.Response(401, json={"error": "bad key"})])
    with pytest.raises(ExternalServiceError, match="HTTP 401"):
        openai_model(server).complete(USER)
    assert len(server.requests) == 1


def test_empty_choices_is_an_external_error() -> None:
    server = ScriptedServer([httpx.Response(200, json={"choices": []})])
    with pytest.raises(ExternalServiceError, match="unexpected shape"):
        openai_model(server).complete(USER)


def test_key_never_appears_in_repr_logs_or_errors() -> None:
    def echo_key(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, text=f"rejected {request.headers['authorization']}")

    def echo_key_5xx(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text=f"oops {request.headers['authorization']}")

    model = openai_model(ScriptedServer([echo_key]))
    with capture_logs() as logs, pytest.raises(ExternalServiceError) as rejected:
        model.complete(USER)
    retried = openai_model(ScriptedServer([echo_key_5xx] * 4))
    with capture_logs() as more_logs, pytest.raises(ExternalServiceError) as exhausted:
        retried.complete(USER)
    texts = [
        repr(model),
        str(model._key),
        str(rejected.value),
        str(exhausted.value),
        json.dumps(logs),
        json.dumps(more_logs),
    ]
    assert all(SECRET not in text for text in texts)
    assert "***" in str(rejected.value)


def test_blank_model_id_is_rejected_and_close_releases_client() -> None:
    model = openai_model(ScriptedServer())
    assert model.default_params == GenerationParams()
    assert model.model_id == MODEL
    model.close()
    with pytest.raises(ConfigurationError):
        OpenAICompatibleChatModel(" ", JsonHttp(httpx.Client(), RetryPolicy(), "t"))
