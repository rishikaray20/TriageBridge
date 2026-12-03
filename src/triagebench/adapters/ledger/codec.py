"""JSON line codec for `LedgerEntry` (strict: exact field set, exact JSON types).

A stored line is `json.dumps(entry.to_dict(), ensure_ascii=False, separators=(",", ":"))`
encoded as UTF-8. Decoding rejects missing or unknown fields and wrong JSON types, so a
decoded entry re-serialises to exactly the dictionary that was hashed
(see `docs/notes/ledger_format.md`).
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import datetime
from typing import cast

from triagebench.domain.errors import IntegrityError
from triagebench.domain.ledger import EntryKind, LedgerEntry

_STRING_FIELDS = (
    "run_id",
    "alert_id",
    "strategy",
    "model",
    "prompt_template_version",
    "kind",
    "timestamp",
    "tool",
    "status",
    "summary",
    "decision",
    "rationale",
    "prev_hash",
    "entry_hash",
)
_INT_FIELDS = ("step", "prompt_tokens", "completion_tokens")
_OBJECT_FIELDS = ("arguments", "data")
FIELDS = frozenset((*_STRING_FIELDS, *_INT_FIELDS, *_OBJECT_FIELDS, "latency_seconds"))


def encode_entry(entry: LedgerEntry) -> bytes:
    """Return the entry as one UTF-8 JSON line, terminated by a newline (LF)."""
    text = json.dumps(entry.to_dict(), ensure_ascii=False, separators=(",", ":"))
    return (text + "\n").encode("utf-8")


def decode_entry(line: bytes) -> LedgerEntry:
    """Parse one stored line (without its newline) back into a `LedgerEntry`.

    Raises:
        IntegrityError: If the line is not UTF-8 JSON or does not match the entry schema.
    """
    try:
        body = json.loads(line.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        msg = f"not a UTF-8 JSON line: {error}"
        raise IntegrityError(msg) from error
    if not isinstance(body, dict):
        raise IntegrityError("a ledger line must be a JSON object")
    _check_schema(body)
    try:
        return _build(body)
    except ValueError as error:  # includes InvariantViolationError
        msg = f"invalid ledger entry: {error}"
        raise IntegrityError(msg) from error


def _check_schema(body: Mapping[str, object]) -> None:
    keys = set(body)
    if keys != FIELDS:
        missing, unknown = sorted(FIELDS - keys), sorted(keys - FIELDS)
        msg = f"wrong fields (missing {missing}, unknown {unknown})"
        raise IntegrityError(msg)
    wrong = [name for name in _STRING_FIELDS if not isinstance(body[name], str)]
    wrong += [name for name in _INT_FIELDS if not _is_int(body[name])]
    wrong += [name for name in _OBJECT_FIELDS if not isinstance(body[name], dict)]
    latency = body["latency_seconds"]
    if isinstance(latency, bool) or not isinstance(latency, int | float):
        wrong.append("latency_seconds")
    if wrong:
        msg = f"wrong JSON types for {wrong}"
        raise IntegrityError(msg)


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _build(body: Mapping[str, object]) -> LedgerEntry:
    # `_check_schema` has checked every JSON type; the casts only tell mypy about it.
    text = {name: cast("str", body[name]) for name in _STRING_FIELDS}
    numbers = {name: cast("int", body[name]) for name in _INT_FIELDS}
    return LedgerEntry(
        run_id=text["run_id"],
        alert_id=text["alert_id"],
        strategy=text["strategy"],
        model=text["model"],
        prompt_template_version=text["prompt_template_version"],
        step=numbers["step"],
        kind=EntryKind(text["kind"]),
        timestamp=datetime.fromisoformat(text["timestamp"]),
        tool=text["tool"],
        arguments=cast("dict[str, object]", body["arguments"]),
        status=text["status"],
        summary=text["summary"],
        prompt_tokens=numbers["prompt_tokens"],
        completion_tokens=numbers["completion_tokens"],
        latency_seconds=cast("float", body["latency_seconds"]),
        decision=text["decision"],
        rationale=text["rationale"],
        data=cast("dict[str, object]", body["data"]),
        prev_hash=text["prev_hash"],
        entry_hash=text["entry_hash"],
    )
