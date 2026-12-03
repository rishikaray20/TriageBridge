"""`ChatModel` over the Ollama HTTP API (`/api/chat`, `/api/tags`).

Request and response shapes are verified in `docs/notes/ollama_api.md` (Ollama 0.40.19).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

import structlog
from pydantic import BaseModel, ConfigDict, Field, JsonValue

from triagebench.adapters.llm.base import make_tool_call, parse_payload
from triagebench.adapters.llm.http import JsonHttp
from triagebench.domain.errors import ConfigurationError
from triagebench.domain.frozen import thaw
from triagebench.domain.llm import (
    ChatMessage,
    GenerationParams,
    ModelResponse,
    ToolCall,
    ToolSpec,
)

_log = structlog.get_logger(component="llm-ollama")


class _Edge(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)


class _Function(_Edge):
    name: str
    arguments: JsonValue = None


class _ToolCall(_Edge):
    id: str | None = None
    function: _Function


class _Message(_Edge):
    content: str | None = ""
    tool_calls: list[_ToolCall] | None = None


class _ChatResponse(_Edge):
    message: _Message
    prompt_eval_count: int = Field(default=0, ge=0)
    eval_count: int = Field(default=0, ge=0)


class _TagModel(_Edge):
    name: str = ""
    model: str = ""
    digest: str


class _Tags(_Edge):
    models: list[_TagModel] = Field(default_factory=list)


def encode_message(message: ChatMessage) -> dict[str, object]:
    """Translate a domain message to Ollama's message object."""
    body: dict[str, object] = {"role": message.role.value, "content": message.content}
    if message.tool_calls:
        body["tool_calls"] = [
            _encode_call(index, call) for index, call in enumerate(message.tool_calls)
        ]
    if message.tool_name:
        body["tool_name"] = message.tool_name
    if message.tool_call_id:
        body["tool_call_id"] = message.tool_call_id
    return body


def _encode_call(index: int, call: ToolCall) -> dict[str, object]:
    function = {"index": index, "name": call.name, "arguments": thaw(call.arguments)}
    encoded: dict[str, object] = {"function": function}
    if call.call_id:
        encoded["id"] = call.call_id
    return encoded


def encode_tool(spec: ToolSpec) -> dict[str, object]:
    """Translate a tool spec to Ollama's (OpenAI-style) function tool."""
    function = {
        "name": spec.name,
        "description": spec.description,
        "parameters": thaw(spec.parameters),
    }
    return {"type": "function", "function": function}


def encode_options(params: GenerationParams) -> dict[str, object]:
    """Ollama `options`: temperature, seed, num_ctx, num_predict and optional top_p."""
    options: dict[str, object] = {
        "temperature": params.temperature,
        "seed": params.seed,
        "num_ctx": params.num_ctx,
        "num_predict": params.max_tokens,
    }
    if params.top_p is not None:
        options["top_p"] = params.top_p
    return options


class OllamaChatModel:
    """Chat completions from a local Ollama server, non-streaming."""

    def __init__(
        self, model_id: str, http: JsonHttp, defaults: GenerationParams | None = None
    ) -> None:
        """Create an adapter for one pulled model.

        Args:
            model_id: The Ollama model name, for example `llama3.2:3b`.
            http: JSON client whose base URL is the Ollama server.
            defaults: Parameters used when `complete` gets `params=None`.
        """
        if not model_id.strip():
            raise ConfigurationError("model_id must be non-empty")
        self._model_id = model_id
        self._http = http
        self._defaults = defaults or GenerationParams()
        self._digest: str | None = None

    def __repr__(self) -> str:
        """Model and backend, nothing else."""
        return f"OllamaChatModel(model_id={self._model_id!r}, http={self._http!r})"

    @property
    def model_id(self) -> str:
        """The Ollama model name."""
        return self._model_id

    @property
    def default_params(self) -> GenerationParams:
        """Parameters used when none are given."""
        return self._defaults

    def close(self) -> None:
        """Release the HTTP connection pool."""
        self._http.close()

    def model_digest(self) -> str:
        """The digest `/api/tags` lists for this model, looked up once per instance.

        Raises:
            ConfigurationError: If the model is not pulled.
            ExternalServiceError: If Ollama is unreachable.
        """
        if self._digest is None:
            self._digest = self._resolve_digest()
        return self._digest

    def _resolve_digest(self) -> str:
        payload, _ = self._http.request("GET", "/api/tags")
        tags = parse_payload(_Tags, payload, "Ollama /api/tags")
        wanted = {self._model_id}
        if ":" not in self._model_id:
            wanted.add(f"{self._model_id}:latest")
        for entry in tags.models:
            if entry.name in wanted or entry.model in wanted:
                return entry.digest
        known = ", ".join(sorted(entry.name for entry in tags.models)) or "none"
        msg = f"Ollama model {self._model_id!r} is not pulled (available: {known})"
        raise ConfigurationError(msg)

    def complete(
        self,
        messages: Sequence[ChatMessage],
        tools: Sequence[ToolSpec] | None = None,
        response_schema: Mapping[str, object] | None = None,
        params: GenerationParams | None = None,
    ) -> ModelResponse:
        """Send one non-streaming `/api/chat` request and return the reply."""
        effective = params or self._defaults
        digest = self.model_digest()
        body = self._request_body(messages, tools, response_schema, effective)
        payload, latency = self._http.request("POST", "/api/chat", body)
        reply = parse_payload(_ChatResponse, payload, "Ollama /api/chat")
        calls = tuple(
            make_tool_call(index, call.function.name, call.function.arguments, call.id)
            for index, call in enumerate(reply.message.tool_calls or ())
        )
        _log.info(
            "llm_completion",
            model=self._model_id,
            prompt_tokens=reply.prompt_eval_count,
            completion_tokens=reply.eval_count,
            tool_calls=len(calls),
            latency_seconds=round(latency, 3),
        )
        return ModelResponse(
            content=reply.message.content or "",
            tool_calls=calls,
            prompt_tokens=reply.prompt_eval_count,
            completion_tokens=reply.eval_count,
            latency_seconds=latency,
            model_id=self._model_id,
            model_digest=digest,
            seed=effective.seed,
        )

    def _request_body(
        self,
        messages: Sequence[ChatMessage],
        tools: Sequence[ToolSpec] | None,
        response_schema: Mapping[str, object] | None,
        params: GenerationParams,
    ) -> dict[str, object]:
        body: dict[str, object] = {
            "model": self._model_id,
            "messages": [encode_message(message) for message in messages],
            "stream": False,
            "think": params.think,
            "options": encode_options(params),
        }
        if tools:
            body["tools"] = [encode_tool(spec) for spec in tools]
        if response_schema is not None:
            body["format"] = thaw(response_schema)
        return body
