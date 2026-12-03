"""Every ChatModel implementation honours the shared contract."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.contracts.llm import ChatModelContract
from tests.fakes_llm import FakeChatModel
from tests.unit.adapters.llm_fixtures import (
    ScriptedServer,
    echo_ollama,
    echo_openai,
    ollama_model,
    openai_model,
)
from triagebench.adapters.llm.cache import CachedChatModel
from triagebench.ports.llm import ChatModel

pytestmark = pytest.mark.unit


class TestOllamaChatModel(ChatModelContract):
    @pytest.fixture
    def chat_model(self) -> ChatModel:
        return ollama_model(ScriptedServer(default=echo_ollama))


class TestOpenAICompatibleChatModel(ChatModelContract):
    @pytest.fixture
    def chat_model(self) -> ChatModel:
        return openai_model(ScriptedServer(default=echo_openai))


class TestCachedChatModel(ChatModelContract):
    @pytest.fixture
    def chat_model(self, tmp_path: Path) -> Iterator[ChatModel]:
        cached = CachedChatModel(
            ollama_model(ScriptedServer(default=echo_ollama)), tmp_path / "c.sqlite"
        )
        yield cached
        cached.close()


class TestDisabledCachedChatModel(ChatModelContract):
    @pytest.fixture
    def chat_model(self, tmp_path: Path) -> ChatModel:
        inner = openai_model(ScriptedServer(default=echo_openai))
        return CachedChatModel(inner, tmp_path / "c.sqlite", enabled=False)


class TestFakeChatModel(ChatModelContract):
    @pytest.fixture
    def chat_model(self) -> ChatModel:
        return FakeChatModel()
