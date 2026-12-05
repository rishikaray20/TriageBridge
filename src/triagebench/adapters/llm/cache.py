"""On-disk SQLite response cache as a `ChatModel` decorator (ADR 0013).

Key: SHA-256 of canonical JSON of (model id, model digest, effective params, messages, tools,
response schema). A hit returns the stored response with `cached=True` and the *original*
token counts and latency, so accounting reflects what the model cost when it actually ran;
the ledger tells hits apart by the `cached` flag.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Mapping, Sequence
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

import structlog

from triagebench.adapters.llm.base import DigestingChatModel, canonical_json, sha256_hex
from triagebench.domain.errors import ExternalServiceError, IntegrityError
from triagebench.domain.frozen import thaw
from triagebench.domain.llm import (
    ChatMessage,
    GenerationParams,
    ModelResponse,
    ToolCall,
    ToolSpec,
)

SCHEMA_VERSION = 1
KEY_FORMAT_VERSION = 1

_log = structlog.get_logger(component="llm-cache")

_DDL = (
    "CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL)",
    (
        "CREATE TABLE IF NOT EXISTS responses ("
        " key TEXT PRIMARY KEY, model_id TEXT NOT NULL, model_digest TEXT NOT NULL,"
        " response TEXT NOT NULL, created_at TEXT NOT NULL)"
    ),
)


def cache_key(
    model_id: str,
    model_digest: str,
    params: GenerationParams,
    messages: Sequence[ChatMessage],
    tools: Sequence[ToolSpec] | None,
    response_schema: Mapping[str, object] | None,
) -> str:
    """SHA-256 over the canonical JSON of everything that determines a reply."""
    material = {
        "key_format": KEY_FORMAT_VERSION,
        "model_id": model_id,
        "model_digest": model_digest,
        "params": asdict(params),
        "messages": [_message_json(message) for message in messages],
        "tools": [
            {"name": t.name, "description": t.description, "parameters": thaw(t.parameters)}
            for t in tools or ()
        ],
        "response_schema": None if response_schema is None else thaw(response_schema),
    }
    return sha256_hex(canonical_json(material))


def _message_json(message: ChatMessage) -> dict[str, object]:
    return {
        "role": message.role.value,
        "content": message.content,
        "tool_calls": [_call_json(call) for call in message.tool_calls],
        "tool_name": message.tool_name,
        "tool_call_id": message.tool_call_id,
    }


def _call_json(call: ToolCall) -> dict[str, object]:
    return {"name": call.name, "arguments": thaw(call.arguments), "call_id": call.call_id}


def response_to_json(response: ModelResponse) -> str:
    """Serialise a response for storage (the `cached` flag is not stored)."""
    record = {
        "content": response.content,
        "tool_calls": [_call_json(call) for call in response.tool_calls],
        "prompt_tokens": response.prompt_tokens,
        "completion_tokens": response.completion_tokens,
        "latency_seconds": response.latency_seconds,
        "model_id": response.model_id,
        "model_digest": response.model_digest,
        "seed": response.seed,
    }
    return canonical_json(record)


def response_from_json(text: str, *, cached: bool) -> ModelResponse:
    """Rebuild a stored response.

    Raises:
        IntegrityError: If the stored record is not a valid response.
    """
    try:
        record = json.loads(text)
        calls = tuple(
            ToolCall(call["name"], call["arguments"], call["call_id"])
            for call in record["tool_calls"]
        )
        return ModelResponse(
            content=record["content"],
            tool_calls=calls,
            prompt_tokens=int(record["prompt_tokens"]),
            completion_tokens=int(record["completion_tokens"]),
            latency_seconds=float(record["latency_seconds"]),
            model_id=record["model_id"],
            model_digest=record["model_digest"],
            seed=int(record["seed"]),
            cached=cached,
        )
    except (ValueError, KeyError, TypeError) as error:
        msg = f"corrupt LLM cache record: {type(error).__name__}"
        raise IntegrityError(msg) from None


class SqliteResponseStore:
    """Key-value store of serialised responses in one SQLite file (WAL mode).

    Thread-safe: the experiment runner triages on worker threads, so the connection may be
    used from any thread and every access is serialised by a lock.
    """

    def __init__(self, path: Path) -> None:
        """Open (and create if needed) the cache database at `path`."""
        self._path = path
        self._lock = threading.Lock()
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            self._conn = sqlite3.connect(path, check_same_thread=False)
            self._conn.execute("PRAGMA journal_mode=WAL")
            for statement in _DDL:
                self._conn.execute(statement)
            self._check_version()
            self._conn.commit()
        except (sqlite3.Error, OSError) as error:
            msg = f"cannot open LLM cache at {path}: {error}"
            raise ExternalServiceError(msg) from None

    def _check_version(self) -> None:
        row = self._conn.execute("SELECT version FROM schema_version").fetchone()
        if row is None:
            self._conn.execute("INSERT INTO schema_version VALUES (?)", (SCHEMA_VERSION,))
        elif int(row[0]) != SCHEMA_VERSION:
            msg = f"LLM cache {self._path} has schema {row[0]}, expected {SCHEMA_VERSION}"
            raise IntegrityError(msg)

    def get(self, key: str) -> str | None:
        """The stored record for `key`, if any."""
        try:
            with self._lock:
                row = self._conn.execute(
                    "SELECT response FROM responses WHERE key = ?", (key,)
                ).fetchone()
        except sqlite3.Error as error:
            raise ExternalServiceError(f"LLM cache read failed: {error}") from None
        return None if row is None else str(row[0])

    def put(self, key: str, response: ModelResponse) -> None:
        """Store (or replace) the record for `key`."""
        created = datetime.now(UTC).isoformat()
        values = (key, response.model_id, response.model_digest, response_to_json(response))
        try:
            with self._lock, self._conn:
                self._conn.execute(
                    "INSERT OR REPLACE INTO responses VALUES (?, ?, ?, ?, ?)", (*values, created)
                )
        except sqlite3.Error as error:
            raise ExternalServiceError(f"LLM cache write failed: {error}") from None

    def close(self) -> None:
        """Close the connection."""
        with self._lock:
            self._conn.close()


class CachedChatModel:
    """Decorator that serves repeated requests from the on-disk cache.

    Errors from the wrapped model propagate and are never cached.
    """

    def __init__(self, inner: DigestingChatModel, path: Path, *, enabled: bool = True) -> None:
        """Wrap `inner`; when `enabled` is False, every call passes through and no file is made.

        Args:
            inner: The model to call on a miss.
            path: SQLite file (`paths.llm_cache`).
            enabled: `llm.cache_enabled`.
        """
        self._inner = inner
        self._store = SqliteResponseStore(path) if enabled else None

    def __repr__(self) -> str:
        """Show the wrapped model."""
        return f"CachedChatModel(inner={self._inner!r}, enabled={self._store is not None})"

    @property
    def model_id(self) -> str:
        """The wrapped model's id."""
        return self._inner.model_id

    @property
    def default_params(self) -> GenerationParams:
        """The wrapped model's defaults."""
        return self._inner.default_params

    def model_digest(self) -> str:
        """The wrapped model's digest."""
        return self._inner.model_digest()

    def close(self) -> None:
        """Close the cache database (the wrapped model is closed by its owner)."""
        if self._store is not None:
            self._store.close()

    def complete(
        self,
        messages: Sequence[ChatMessage],
        tools: Sequence[ToolSpec] | None = None,
        response_schema: Mapping[str, object] | None = None,
        params: GenerationParams | None = None,
    ) -> ModelResponse:
        """Return a cached reply if one exists, otherwise call the wrapped model and store it."""
        effective = params or self._inner.default_params
        if self._store is None:
            return self._inner.complete(messages, tools, response_schema, effective)
        key = cache_key(
            self.model_id, self.model_digest(), effective, messages, tools, response_schema
        )
        stored = self._store.get(key)
        if stored is not None:
            _log.debug("llm_cache_hit", model=self.model_id, key=key[:16])
            return response_from_json(stored, cached=True)
        response = self._inner.complete(messages, tools, response_schema, effective)
        self._store.put(key, response)
        _log.debug("llm_cache_store", model=self.model_id, key=key[:16])
        return response
