"""Loads `config/checklists.yaml` into the gate's `Checklist` (ADR 0014)."""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from triagebench.adapters.config._yaml import read_yaml
from triagebench.application.strategies.checklist import (
    DEFAULT_GROUP,
    Checklist,
    GroupRequirements,
    RequiredCheck,
)
from triagebench.domain.errors import ConfigurationError, InvariantViolationError
from triagebench.domain.telemetry import EventDataset


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class _Check(_Frozen):
    tool: str = Field(min_length=1)
    source: EventDataset | None = None


class _Group(_Frozen):
    sources: tuple[EventDataset, ...] = ()
    checks: tuple[_Check, ...] = ()


class _ChecklistFile(_Frozen):
    version: int = Field(ge=1)
    positive_evidence_tools: tuple[str, ...] = Field(min_length=1)
    groups: dict[str, _Group]


def _tools_of(parsed: _ChecklistFile) -> set[str]:
    tools = set(parsed.positive_evidence_tools)
    for group in parsed.groups.values():
        tools.update(check.tool for check in group.checks)
    return tools


def load_checklist(path: Path, known_tools: Iterable[str] | None = None) -> Checklist:
    """Return the versioned checklist.

    Args:
        path: The YAML file.
        known_tools: If given, every tool named in the file must be one of these.

    Raises:
        NotFoundError: If the file is missing.
        ConfigurationError: If it is malformed, lacks a `default` group or names an
            unknown tool.
    """
    try:
        parsed = _ChecklistFile.model_validate(read_yaml(path))
    except ValidationError as exc:
        msg = f"invalid checklist file {path}: {exc}"
        raise ConfigurationError(msg) from exc
    if known_tools is not None:
        unknown = sorted(_tools_of(parsed) - set(known_tools))
        if unknown:
            msg = f"checklist {path} names unknown tools: {unknown}"
            raise ConfigurationError(msg)
    groups = {
        name: GroupRequirements(
            checks=tuple(RequiredCheck(c.tool, c.source) for c in group.checks),
            sources=group.sources,
        )
        for name, group in parsed.groups.items()
    }
    try:
        return Checklist(parsed.version, frozenset(parsed.positive_evidence_tools), groups)
    except InvariantViolationError as exc:
        msg = f"invalid checklist {path} (it needs a {DEFAULT_GROUP!r} group): {exc}"
        raise ConfigurationError(msg) from exc
