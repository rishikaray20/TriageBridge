"""Lenient repair of common small-model tool-argument mistakes (ADR 0017).

The Phase 2 dev runs showed two systematic, meaning-preserving mistakes: list arguments
sent as JSON-encoded strings (the string `'["mail.syslog"]'`) and host names copied with
their IP (`"mail (172.19.130.4)"`). `ArgumentNormalizer` repairs exactly these before
validation and reports every repair, which the session writes to the ledger. Anything else
is left for validation to reject. A strict registry (no normalizer) is the ablation.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass

HOST_WITH_IP = re.compile(r"^\s*(?P<host>[^\s()]+)\s*\(\s*[0-9A-Fa-f:.]+\s*\)\s*$")
HOST_FIELDS = ("host",)


@dataclass(frozen=True, slots=True)
class NormalizedArguments:
    """Arguments after repair and a description of each repair applied."""

    arguments: dict[str, object]
    coercions: tuple[str, ...]


def _array_fields(schema: Mapping[str, object]) -> frozenset[str]:
    """Top-level properties whose JSON Schema allows an array."""
    properties = schema.get("properties")
    if not isinstance(properties, Mapping):
        return frozenset()
    return frozenset(name for name, spec in properties.items() if _allows_array(spec))


def _allows_array(spec: object) -> bool:
    if not isinstance(spec, Mapping):
        return False
    if spec.get("type") == "array":
        return True
    options = spec.get("anyOf", ())
    return isinstance(options, list) and any(_allows_array(option) for option in options)


def _parse_list(text: str) -> list[object] | None:
    """A list from a JSON (or single-quoted JSON-like) string, else None."""
    for candidate in (text, text.replace("'", '"')):
        try:
            value = json.loads(candidate)
        except ValueError:
            continue
        if isinstance(value, list):
            return value
    return None


class ArgumentNormalizer:
    """Repairs list-as-string and host-with-IP arguments; reports what it changed."""

    def normalize(
        self, arguments: Mapping[str, object], schema: Mapping[str, object]
    ) -> NormalizedArguments:
        """Return repaired arguments for a tool whose input JSON Schema is `schema`."""
        repaired = dict(arguments)
        notes: list[str] = []
        for name in _array_fields(schema):
            value = repaired.get(name)
            if isinstance(value, str) and (parsed := _parse_list(value)) is not None:
                repaired[name] = parsed
                notes.append(f"{name}: parsed a JSON string into a list")
        for name in HOST_FIELDS:
            value = repaired.get(name)
            if isinstance(value, str) and (match := HOST_WITH_IP.match(value)):
                repaired[name] = match["host"]
                notes.append(f"{name}: dropped the IP suffix from {value!r}")
        return NormalizedArguments(repaired, tuple(notes))
