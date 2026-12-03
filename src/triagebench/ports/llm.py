"""Port for chat models (Ollama, OpenAI-compatible servers, caches, fakes)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Protocol

from triagebench.domain.llm import ChatMessage, GenerationParams, ModelResponse, ToolSpec


class ChatModel(Protocol):
    """Completes a conversation, optionally with tools or a JSON-schema-constrained reply.

    Implementations raise `ExternalServiceError` when the backend fails after their bounded
    retries. They never log credentials.
    """

    @property
    def model_id(self) -> str:
        """The model name as configured (for example `qwen3:4b`)."""
        ...

    def complete(
        self,
        messages: Sequence[ChatMessage],
        tools: Sequence[ToolSpec] | None = None,
        response_schema: Mapping[str, object] | None = None,
        params: GenerationParams | None = None,
    ) -> ModelResponse:
        """Return the model's next message.

        Args:
            messages: The conversation so far.
            tools: Tools the model may call; None or empty means no tool calling.
            response_schema: A JSON Schema the reply content must follow, if any.
            params: Sampling options; None means the adapter's defaults.
        """
        ...
