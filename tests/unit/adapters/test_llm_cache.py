"""CachedChatModel and its SQLite store (tmp_path only)."""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

import pytest

from tests.unit.adapters.llm_fixtures import ScriptedServer, echo_ollama, ollama_model
from triagebench.adapters.llm.cache import (
    CachedChatModel,
    SqliteResponseStore,
    cache_key,
    response_from_json,
    response_to_json,
)
from triagebench.domain.errors import ExternalServiceError, IntegrityError
from triagebench.domain.llm import ChatMessage, GenerationParams, ModelResponse, ToolCall, ToolSpec

pytestmark = pytest.mark.unit

USER = (ChatMessage.user("alert"),)
TOOL = ToolSpec("t", "a tool", {"type": "object"})
SCHEMA: dict[str, object] = {"type": "object"}


class CountingModel:
    """A minimal DigestingChatModel that counts calls."""

    def __init__(self, digest: str = "d1") -> None:
        self.calls: list[GenerationParams | None] = []
        self.digest = digest

    @property
    def model_id(self) -> str:
        return "m"

    @property
    def default_params(self) -> GenerationParams:
        return GenerationParams(seed=42)

    def model_digest(self) -> str:
        return self.digest

    def complete(
        self,
        messages: Sequence[ChatMessage],
        tools: Sequence[ToolSpec] | None = None,
        response_schema: object = None,
        params: GenerationParams | None = None,
    ) -> ModelResponse:
        del messages, tools, response_schema
        self.calls.append(params)
        seed = params.seed if params else 0
        call = ToolCall("t", {"x": [1]}, "c1")
        return ModelResponse("reply", (call,), 10, 5, 3.5, "m", self.digest, seed)


def test_miss_then_hit_keeps_original_accounting(tmp_path: Path) -> None:
    inner = CountingModel()
    cached = CachedChatModel(inner, tmp_path / "cache.sqlite")
    first = cached.complete(USER)
    second = cached.complete(USER)
    assert len(inner.calls) == 1
    assert inner.calls[0] == GenerationParams(seed=42)
    assert not first.cached
    assert second.cached
    assert replace(second, cached=False) == first
    assert (second.prompt_tokens, second.completion_tokens, second.latency_seconds) == (10, 5, 3.5)
    cached.close()


def test_persistence_across_instances(tmp_path: Path) -> None:
    path = tmp_path / "nested" / "cache.sqlite"
    CachedChatModel(CountingModel(), path).complete(USER)
    inner = CountingModel()
    reopened = CachedChatModel(inner, path)
    assert reopened.complete(USER).cached
    assert inner.calls == []


def test_disabled_cache_passes_through_and_creates_no_file(tmp_path: Path) -> None:
    inner = CountingModel()
    path = tmp_path / "cache.sqlite"
    cached = CachedChatModel(inner, path, enabled=False)
    assert not cached.complete(USER).cached
    assert not cached.complete(USER).cached
    assert len(inner.calls) == 2
    assert not path.exists()
    assert "enabled=False" in repr(cached)
    cached.close()


def test_explicit_default_params_hit_the_same_entry(tmp_path: Path) -> None:
    inner = CountingModel()
    cached = CachedChatModel(inner, tmp_path / "c.sqlite")
    cached.complete(USER)
    assert cached.complete(USER, params=GenerationParams(seed=42)).cached


def _key(**overrides: object) -> str:
    base: dict[str, object] = {
        "model_id": "m",
        "model_digest": "d",
        "params": GenerationParams(),
        "messages": USER,
        "tools": [TOOL],
        "response_schema": SCHEMA,
    }
    base.update(overrides)
    return cache_key(**base)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "override",
    [
        {"model_id": "other"},
        {"model_digest": "d2"},
        {"params": GenerationParams(seed=1)},
        {"params": GenerationParams(temperature=0.5)},
        {"params": GenerationParams(think=True)},
        {"messages": (ChatMessage.user("alert 2"),)},
        {"messages": (*USER, ChatMessage.assistant("x", (ToolCall("t", {}, "c"),)))},
        {"tools": None},
        {"tools": [ToolSpec("t", "other description", {"type": "object"})]},
        {"response_schema": None},
        {"response_schema": {"type": "array"}},
    ],
)
def test_key_is_sensitive_to_each_component(override: dict[str, object]) -> None:
    assert _key(**override) != _key()


def test_key_is_deterministic_and_order_independent_for_mappings() -> None:
    assert _key(response_schema={"a": 1, "b": 2}) == _key(response_schema={"b": 2, "a": 1})
    assert len(_key()) == 64


def test_digest_change_misses(tmp_path: Path) -> None:
    path = tmp_path / "c.sqlite"
    CachedChatModel(CountingModel("d1"), path).complete(USER)
    inner = CountingModel("d2")
    assert not CachedChatModel(inner, path).complete(USER).cached
    assert len(inner.calls) == 1


def test_inner_errors_propagate_and_are_not_cached(tmp_path: Path) -> None:
    class Failing(CountingModel):
        def complete(
            self,
            messages: Sequence[ChatMessage],
            tools: Sequence[ToolSpec] | None = None,
            response_schema: object = None,
            params: GenerationParams | None = None,
        ) -> ModelResponse:
            del messages, tools, response_schema, params
            raise ExternalServiceError("down")

    cached = CachedChatModel(Failing(), tmp_path / "c.sqlite")
    with pytest.raises(ExternalServiceError):
        cached.complete(USER)
    inner = CountingModel()
    assert not CachedChatModel(inner, tmp_path / "c.sqlite").complete(USER).cached


def test_wraps_real_adapter(tmp_path: Path) -> None:
    server = ScriptedServer(default=echo_ollama)
    cached = CachedChatModel(ollama_model(server), tmp_path / "c.sqlite")
    cached.complete(USER, tools=[TOOL])
    hit = cached.complete(USER, tools=[TOOL])
    assert hit.cached
    assert hit.tool_calls[0].name == "t"
    assert len(server.requests) == 1
    assert cached.model_id == "llama3.2:3b"
    assert cached.default_params == GenerationParams()


def test_round_trip_and_corrupt_records() -> None:
    response = CountingModel().complete(USER, params=GenerationParams(seed=3))
    assert response_from_json(response_to_json(response), cached=False) == response
    with pytest.raises(IntegrityError, match="corrupt"):
        response_from_json('{"content": "x"}', cached=True)
    with pytest.raises(IntegrityError):
        response_from_json("not json", cached=True)


def test_schema_version_mismatch_and_unopenable_paths(tmp_path: Path) -> None:
    path = tmp_path / "c.sqlite"
    SqliteResponseStore(path).close()
    with sqlite3.connect(path) as conn:
        conn.execute("UPDATE schema_version SET version = 99")
    conn.close()
    with pytest.raises(IntegrityError, match="schema 99"):
        SqliteResponseStore(path)
    blocker = tmp_path / "file"
    blocker.write_text("x")
    with pytest.raises(ExternalServiceError, match="cannot open"):
        SqliteResponseStore(blocker / "c.sqlite")


def test_store_errors_are_translated(tmp_path: Path) -> None:
    store = SqliteResponseStore(tmp_path / "c.sqlite")
    store.close()
    with pytest.raises(ExternalServiceError, match="read failed"):
        store.get("k")
    response = CountingModel().complete(USER)
    with pytest.raises(ExternalServiceError, match="write failed"):
        store.put("k", response)


def test_cache_works_from_worker_threads(tmp_path: Path) -> None:
    model = CachedChatModel(CountingModel(), tmp_path / "cache.sqlite")
    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(model.complete, USER).result()
        second = pool.submit(model.complete, USER).result()
    assert not first.cached
    assert second.cached
    model.close()
