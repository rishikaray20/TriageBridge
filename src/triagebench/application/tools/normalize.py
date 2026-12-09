"""Lenient repair of common small-model tool-argument mistakes (ADR 0017, ADR 0022).

The dev runs showed three systematic, meaning-preserving mistakes: list arguments sent as
JSON-encoded strings (the string `'["mail.syslog"]'`), host names copied with their IP
(`"mail (172.19.130.4)"`) and the singular `source` where the schema has the list
`sources`. Each is one `ArgumentRepair` rule; `ArgumentNormalizer` applies the rules in
order before validation and reports every repair, which the session writes to the ledger
(`data.coercions`) and the results store counts (`argument_repairs`). Anything else is left
for validation to reject: an ambiguous name (`entity` for a host *or* a user) is never
guessed. A strict registry (no normalizer) is the ablation.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

HOST_WITH_IP = re.compile(r"^\s*(?P<host>[^\s()]+)\s*\(\s*[0-9A-Fa-f:.]+\s*\)\s*$")
HOST_FIELDS = ("host",)
# Singular names a model uses for a list argument: alias -> schema property.
SINGULAR_ALIASES: Mapping[str, str] = {"source": "sources"}


@dataclass(frozen=True, slots=True)
class NormalizedArguments:
    """Arguments after repair and a description of each repair applied."""

    arguments: dict[str, object]
    coercions: tuple[str, ...]


class ArgumentRepair(Protocol):
    """One meaning-preserving repair; mutates `arguments` and returns its notes."""

    def apply(self, arguments: dict[str, object], schema: Mapping[str, object]) -> list[str]:
        """Repair `arguments` in place for a tool with input JSON Schema `schema`."""
        ...


def _properties(schema: Mapping[str, object]) -> Mapping[str, object]:
    properties = schema.get("properties")
    return properties if isinstance(properties, Mapping) else {}


def _array_fields(schema: Mapping[str, object]) -> frozenset[str]:
    """Top-level properties whose JSON Schema allows an array."""
    return frozenset(name for name, spec in _properties(schema).items() if _allows_array(spec))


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


class ListFromString:
    """A JSON-encoded string where the schema allows an array becomes that list."""

    def apply(self, arguments: dict[str, object], schema: Mapping[str, object]) -> list[str]:
        """Parse string values of array properties."""
        notes: list[str] = []
        for name in sorted(_array_fields(schema)):
            value = arguments.get(name)
            if isinstance(value, str) and (parsed := _parse_list(value)) is not None:
                arguments[name] = parsed
                notes.append(f"{name}: parsed a JSON string into a list")
        return notes


class HostWithoutIp:
    """`host: "mail (172.19.130.4)"` becomes `host: "mail"`."""

    def apply(self, arguments: dict[str, object], schema: Mapping[str, object]) -> list[str]:  # noqa: ARG002 - the protocol passes the schema to every rule
        """Drop a parenthesised IP suffix from host fields."""
        notes: list[str] = []
        for name in HOST_FIELDS:
            value = arguments.get(name)
            if isinstance(value, str) and (match := HOST_WITH_IP.match(value)):
                arguments[name] = match["host"]
                notes.append(f"{name}: dropped the IP suffix from {value!r}")
        return notes


class SingularAlias:
    """`source: "x"` becomes `sources: ["x"]` when the schema has only the list name."""

    def __init__(self, aliases: Mapping[str, str] = SINGULAR_ALIASES) -> None:
        """Use `aliases` (alias -> list property)."""
        self._aliases = dict(aliases)

    def apply(self, arguments: dict[str, object], schema: Mapping[str, object]) -> list[str]:
        """Rename an alias to its list property; never overwrite a given list."""
        properties = _properties(schema)
        notes: list[str] = []
        for alias, target in self._aliases.items():
            if alias not in arguments or alias in properties or target not in properties:
                continue
            if target in arguments:
                continue
            arguments[target] = _as_list(arguments.pop(alias))
            notes.append(f"{alias}: renamed to {target} (a list)")
        return notes


def _as_list(value: object) -> list[object]:
    if isinstance(value, list):
        return value
    if isinstance(value, str) and (parsed := _parse_list(value)) is not None:
        return parsed
    return [value]


DEFAULT_REPAIRS: tuple[ArgumentRepair, ...] = (SingularAlias(), ListFromString(), HostWithoutIp())


class ArgumentNormalizer:
    """Applies the repair rules in order; reports what it changed."""

    def __init__(self, repairs: Sequence[ArgumentRepair] = DEFAULT_REPAIRS) -> None:
        """Use `repairs` in order."""
        self._repairs = tuple(repairs)

    def normalize(
        self, arguments: Mapping[str, object], schema: Mapping[str, object]
    ) -> NormalizedArguments:
        """Return repaired arguments for a tool whose input JSON Schema is `schema`."""
        repaired = dict(arguments)
        notes: list[str] = []
        for repair in self._repairs:
            notes.extend(repair.apply(repaired, schema))
        return NormalizedArguments(repaired, tuple(notes))
