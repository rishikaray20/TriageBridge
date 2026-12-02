"""Deep-freezing of JSON-like values so raw payloads stay immutable inside domain objects."""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType

type JsonScalar = str | int | float | bool | None
type FrozenJson = JsonScalar | tuple[FrozenJson, ...] | Mapping[str, FrozenJson]


def freeze(value: object) -> FrozenJson:
    """Recursively convert dicts to read-only mappings and lists to tuples.

    Args:
        value: A JSON-compatible value (as produced by `json.loads`).

    Raises:
        TypeError: If `value` contains a type JSON cannot represent.
    """
    if value is None or isinstance(value, str | int | float | bool):
        return value
    if isinstance(value, Mapping):
        return MappingProxyType({str(key): freeze(item) for key, item in value.items()})
    if isinstance(value, list | tuple):
        return tuple(freeze(item) for item in value)
    msg = f"cannot freeze value of type {type(value).__name__}"
    raise TypeError(msg)


def freeze_mapping(value: Mapping[str, object]) -> Mapping[str, FrozenJson]:
    """Freeze a top-level JSON object."""
    return MappingProxyType({str(key): freeze(item) for key, item in value.items()})


def thaw(value: object) -> object:
    """Convert a frozen value back to plain dicts and lists (for serialisation at the edges)."""
    if isinstance(value, Mapping):
        return {key: thaw(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [thaw(item) for item in value]
    return value
