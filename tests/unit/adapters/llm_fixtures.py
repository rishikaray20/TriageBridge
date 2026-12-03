"""Synthetic HTTP backends for the chat-model adapter tests (httpx.MockTransport, no network)."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field

import httpx

from triagebench.adapters.llm.base import RetryPolicy, Timing
from triagebench.adapters.llm.http import JsonHttp
from triagebench.adapters.llm.ollama import OllamaChatModel
from triagebench.adapters.llm.openai_compatible import OpenAICompatibleChatModel
from triagebench.domain.llm import GenerationParams

OLLAMA_URL = "http://ollama.test:11434"
OPENAI_URL = "http://llamacpp.test:8080/v1"
MODEL = "llama3.2:3b"
DIGEST = "a80c4f17acd55265feec403c7aef86be0c25983ab279d83f3bcd3abbcb5b8b72"
SECRET = "sk-test-SECRET-value-123"  # noqa: S105 - synthetic key for redaction tests

type Step = httpx.Response | Exception | Callable[[httpx.Request], httpx.Response]


@dataclass
class FakeClock:
    """Monotonic clock that advances by `step` seconds per reading."""

    now: float = 100.0
    step: float = 0.25

    def __call__(self) -> float:
        value = self.now
        self.now += self.step
        return value


@dataclass
class SleepRecorder:
    """Records requested sleeps instead of sleeping."""

    delays: list[float] = field(default_factory=list)

    def __call__(self, seconds: float) -> None:
        self.delays.append(seconds)


@dataclass
class ScriptedServer:
    """Answers `/api/tags` itself and plays `steps` for every other request, in order.

    When the script is exhausted, `default` builds the reply.
    """

    steps: list[Step] = field(default_factory=list)
    default: Callable[[httpx.Request], httpx.Response] | None = None
    requests: list[httpx.Request] = field(default_factory=list)
    tags: list[Mapping[str, object]] = field(
        default_factory=lambda: [{"name": MODEL, "model": MODEL, "digest": DIGEST}]
    )

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": self.tags})
        self.requests.append(request)
        if not self.steps:
            assert self.default is not None, "unexpected extra request"
            return self.default(request)
        step = self.steps.pop(0)
        if isinstance(step, Exception):
            raise step
        if isinstance(step, httpx.Response):
            return step
        return step(request)

    def bodies(self) -> list[dict[str, object]]:
        """Decoded JSON bodies of the recorded (non-tags) requests."""
        return [json.loads(request.content) for request in self.requests]


def ollama_reply(
    content: str = "", tool_calls: Sequence[object] | None = None, **extra: object
) -> httpx.Response:
    """An `/api/chat` reply shaped like the one observed from Ollama 0.40.19."""
    message: dict[str, object] = {"role": "assistant", "content": content}
    if tool_calls is not None:
        message["tool_calls"] = list(tool_calls)
    body: dict[str, object] = {
        "model": MODEL,
        "created_at": "2026-12-03T10:18:05.9288452Z",
        "message": message,
        "done": True,
        "done_reason": "stop",
        "total_duration": 47167669200,
        "prompt_eval_count": 159,
        "eval_count": 14,
    }
    body.update(extra)
    return httpx.Response(200, json=body)


def openai_reply(
    content: str | None = "", tool_calls: Sequence[object] | None = None, **extra: object
) -> httpx.Response:
    """A Chat Completions reply in the documented OpenAI shape."""
    message: dict[str, object] = {"role": "assistant", "content": content}
    if tool_calls is not None:
        message["tool_calls"] = list(tool_calls)
    body: dict[str, object] = {
        "id": "chatcmpl-1",
        "object": "chat.completion",
        "model": MODEL,
        "choices": [{"index": 0, "message": message, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 21, "completion_tokens": 7, "total_tokens": 28},
    }
    body.update(extra)
    return httpx.Response(200, json=body)


def echo_ollama(request: httpx.Request) -> httpx.Response:
    """Reply with a tool call when tools are offered, else with JSON text."""
    body = json.loads(request.content)
    if body.get("tools"):
        name = body["tools"][0]["function"]["name"]
        return ollama_reply(tool_calls=[{"function": {"name": name, "arguments": {"q": "x"}}}])
    return ollama_reply('{"ok": true}')


def echo_openai(request: httpx.Request) -> httpx.Response:
    """Reply with a tool call when tools are offered, else with JSON text."""
    body = json.loads(request.content)
    if body.get("tools"):
        name = body["tools"][0]["function"]["name"]
        call = {"id": "c1", "type": "function", "function": {"name": name, "arguments": "{}"}}
        return openai_reply(None, tool_calls=[call])
    return openai_reply('{"ok": true}')


def json_http(
    server: ScriptedServer,
    base_url: str,
    policy: RetryPolicy | None = None,
    timing: Timing | None = None,
) -> JsonHttp:
    """A JsonHttp over the scripted server."""
    client = httpx.Client(base_url=base_url, transport=httpx.MockTransport(server))
    return JsonHttp(client, policy or RetryPolicy(30.0, 3, 2.0), "llm-test", timing)


def ollama_model(
    server: ScriptedServer,
    policy: RetryPolicy | None = None,
    timing: Timing | None = None,
    defaults: GenerationParams | None = None,
) -> OllamaChatModel:
    """An Ollama adapter over the scripted server."""
    timing = timing or Timing(sleep=SleepRecorder(), clock=FakeClock())
    return OllamaChatModel(MODEL, json_http(server, OLLAMA_URL, policy, timing), defaults)


def openai_model(
    server: ScriptedServer,
    environ: Mapping[str, str] | None = None,
    policy: RetryPolicy | None = None,
    timing: Timing | None = None,
) -> OpenAICompatibleChatModel:
    """An OpenAI-compatible adapter over the scripted server, with a key in its environment."""
    timing = timing or Timing(sleep=SleepRecorder(), clock=FakeClock())
    env = {"TB_OPENAI_API_KEY": SECRET} if environ is None else environ
    http = json_http(server, OPENAI_URL, policy, timing)
    return OpenAICompatibleChatModel(MODEL, http, None, "TB_OPENAI_API_KEY", env)
