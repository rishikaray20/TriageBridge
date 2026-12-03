"""`ChatModel` over an OpenAI-compatible `/chat/completions` endpoint (llama.cpp, vLLM, ...).

Disabled by default (`llm.openai_compatible_enabled`). The API key is read from the
environment variable named in settings only; it is kept in a `_Secret` that never appears in
`repr`, logs, errors or cache keys. Shapes are verified in `docs/notes/ollama_api.md`.
"""

from __future__ import annotations

import os
from collections.abc import Mapping, Sequence

import structlog
from pydantic import BaseModel, ConfigDict, Field

from triagebench.adapters.llm.base import (
    canonical_json,
    make_tool_call,
    parse_payload,
    sha256_hex,
)
from triagebench.adapters.llm.http import JsonHttp
from triagebench.domain.errors import ConfigurationError
from triagebench.domain.frozen import thaw
from triagebench.domain.llm import (
    ChatMessage,
    GenerationParams,
    ModelResponse,
    Role,
    ToolSpec,
)

_log = structlog.get_logger(component="llm-openai-compatible")
_SCHEMA_NAME = "response"


class _Secret:
    """Holds a credential; prints as `***`."""

    __slots__ = ("_value",)

    def __init__(self, value: str) -> None:
        self._value = value

    def __repr__(self) -> str:
        return "_Secret('***')"

    __str__ = __repr__

    def reveal(self) -> str:
        """The raw value, for the Authorization header only."""
        return self._value


class _Edge(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)


class _Function(_Edge):
    name: str
    # OpenAI sends a JSON string; some servers send an object. Normalised in make_tool_call.
    arguments: str | dict[str, object] | None = None


class _ToolCall(_Edge):
    id: str | None = None
    function: _Function


class _Message(_Edge):
    content: str | None = None
    tool_calls: list[_ToolCall] | None = None


class _Choice(_Edge):
    message: _Message


class _Usage(_Edge):
    prompt_tokens: int = Field(default=0, ge=0)
    completion_tokens: int = Field(default=0, ge=0)


class _Completion(_Edge):
    choices: list[_Choice] = Field(min_length=1)
    usage: _Usage | None = None
    system_fingerprint: str | None = None


def encode_message(message: ChatMessage) -> dict[str, object]:
    """Translate a domain message to an OpenAI Chat Completions message."""
    body: dict[str, object] = {"role": message.role.value, "content": message.content}
    if message.tool_calls:
        body["tool_calls"] = [
            {
                "id": call.call_id,
                "type": "function",
                "function": {"name": call.name, "arguments": canonical_json(call.arguments)},
            }
            for call in message.tool_calls
        ]
    if message.role is Role.TOOL:
        body["tool_call_id"] = message.tool_call_id
    return body


def encode_tool(spec: ToolSpec) -> dict[str, object]:
    """Translate a tool spec to an OpenAI function tool."""
    function = {
        "name": spec.name,
        "description": spec.description,
        "parameters": thaw(spec.parameters),
    }
    return {"type": "function", "function": function}


class OpenAICompatibleChatModel:
    """Chat completions from any server that speaks the OpenAI Chat Completions API."""

    def __init__(
        self,
        model_id: str,
        http: JsonHttp,
        defaults: GenerationParams | None = None,
        api_key_env: str = "TB_OPENAI_API_KEY",
        environ: Mapping[str, str] | None = None,
    ) -> None:
        """Create an adapter for one served model.

        Args:
            model_id: The model name the server expects.
            http: JSON client whose base URL ends in `/v1` (requests go to `chat/completions`).
            defaults: Parameters used when `complete` gets `params=None`.
            api_key_env: Name of the environment variable holding the key (empty: no key).
            environ: Environment to read (tests); defaults to `os.environ`.
        """
        if not model_id.strip():
            raise ConfigurationError("model_id must be non-empty")
        self._model_id = model_id
        self._http = http
        self._defaults = defaults or GenerationParams()
        env = os.environ if environ is None else environ
        key = env.get(api_key_env, "") if api_key_env else ""
        self._key = _Secret(key) if key else None
        self._base_identity = f"{http.base_url}\n{model_id}"

    def __repr__(self) -> str:
        """Model and backend only; the key is never shown."""
        return f"OpenAICompatibleChatModel(model_id={self._model_id!r}, http={self._http!r})"

    @property
    def model_id(self) -> str:
        """The served model name."""
        return self._model_id

    @property
    def default_params(self) -> GenerationParams:
        """Parameters used when none are given."""
        return self._defaults

    def close(self) -> None:
        """Release the HTTP connection pool."""
        self._http.close()

    def model_digest(self) -> str:
        """SHA-256 of base URL and model name (the server publishes no weight digest)."""
        return sha256_hex(self._base_identity)

    def complete(
        self,
        messages: Sequence[ChatMessage],
        tools: Sequence[ToolSpec] | None = None,
        response_schema: Mapping[str, object] | None = None,
        params: GenerationParams | None = None,
    ) -> ModelResponse:
        """Send one non-streaming chat completion request and return the reply."""
        effective = params or self._defaults
        body = self._request_body(messages, tools, response_schema, effective)
        headers, secrets = self._auth()
        payload, latency = self._http.request(
            "POST", "chat/completions", body, headers=headers, redact=secrets
        )
        reply = parse_payload(_Completion, payload, "OpenAI-compatible chat/completions")
        message = reply.choices[0].message
        calls = tuple(
            make_tool_call(index, call.function.name, call.function.arguments, call.id)
            for index, call in enumerate(message.tool_calls or ())
        )
        usage = reply.usage or _Usage()
        _log.info(
            "llm_completion",
            model=self._model_id,
            prompt_tokens=usage.prompt_tokens,
            completion_tokens=usage.completion_tokens,
            tool_calls=len(calls),
            latency_seconds=round(latency, 3),
        )
        return ModelResponse(
            content=message.content or "",
            tool_calls=calls,
            prompt_tokens=usage.prompt_tokens,
            completion_tokens=usage.completion_tokens,
            latency_seconds=latency,
            model_id=self._model_id,
            model_digest=self._response_digest(reply.system_fingerprint),
            seed=effective.seed,
        )

    def _auth(self) -> tuple[dict[str, str] | None, tuple[str, ...]]:
        if self._key is None:
            return None, ()
        key = self._key.reveal()
        return {"Authorization": f"Bearer {key}"}, (key,)

    def _response_digest(self, fingerprint: str | None) -> str:
        if not fingerprint:
            return self.model_digest()
        return sha256_hex(f"{self._base_identity}\n{fingerprint}")

    def _request_body(
        self,
        messages: Sequence[ChatMessage],
        tools: Sequence[ToolSpec] | None,
        response_schema: Mapping[str, object] | None,
        params: GenerationParams,
    ) -> dict[str, object]:
        # num_ctx and think have no Chat Completions equivalent; the server's own settings apply.
        body: dict[str, object] = {
            "model": self._model_id,
            "messages": [encode_message(message) for message in messages],
            "stream": False,
            "temperature": params.temperature,
            "seed": params.seed,
            "max_tokens": params.max_tokens,
        }
        if params.top_p is not None:
            body["top_p"] = params.top_p
        if tools:
            body["tools"] = [encode_tool(spec) for spec in tools]
        if response_schema is not None:
            schema = {"name": _SCHEMA_NAME, "schema": thaw(response_schema)}
            body["response_format"] = {"type": "json_schema", "json_schema": schema}
        return body
