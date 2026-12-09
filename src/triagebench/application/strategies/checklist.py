"""The rule-group checklist of the evidence-sufficiency gate (`config/checklists.yaml`).

Each Wazuh rule group maps to the checks an investigation must run before a DISMISS and to
the log sources whose coverage must be verified. An alert's requirements are the union over
its matched groups, or the `default` entry when none matches (ADR 0014).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType

from triagebench.domain.errors import InvariantViolationError
from triagebench.domain.telemetry import EventDataset

DEFAULT_GROUP = "default"


@dataclass(frozen=True, slots=True)
class RequiredCheck:
    """A tool that must have run, optionally over a specific log source."""

    tool: str
    source: EventDataset | None = None

    def __post_init__(self) -> None:
        """Require a tool name."""
        if not self.tool.strip():
            raise InvariantViolationError("RequiredCheck.tool must be non-empty")

    def describe(self) -> str:
        """The call to make, in the tools' own argument syntax, for gate messages.

        Regression (ADR 0022): the old form `tool (source=x)` named an argument that does
        not exist; models copied it and every such call failed validation.
        """
        if self.source is None:
            return self.tool
        return f'{self.tool} with sources=["{self.source}"]'


@dataclass(frozen=True, slots=True)
class GroupRequirements:
    """What one rule group requires."""

    checks: tuple[RequiredCheck, ...] = ()
    sources: tuple[EventDataset, ...] = ()


@dataclass(frozen=True, slots=True)
class AlertRequirements:
    """The union of requirements for one alert's rule groups."""

    matched_groups: tuple[str, ...]
    checks: tuple[RequiredCheck, ...]
    sources: tuple[EventDataset, ...]


@dataclass(frozen=True, slots=True)
class Checklist:
    """Versioned mapping from rule groups to requirements, plus the positive-evidence tools."""

    version: int
    positive_evidence_tools: frozenset[str]
    groups: Mapping[str, GroupRequirements] = field(default_factory=dict)

    def __post_init__(self) -> None:
        """Require a version, positive tools and a default entry; freeze the mapping."""
        if self.version < 1:
            raise InvariantViolationError("checklist version must be >= 1")
        if not self.positive_evidence_tools:
            raise InvariantViolationError("checklist needs positive_evidence_tools")
        if DEFAULT_GROUP not in self.groups:
            raise InvariantViolationError("checklist needs a 'default' group")
        object.__setattr__(self, "groups", MappingProxyType(dict(self.groups)))

    def requirements_for(self, rule_groups: Iterable[str]) -> AlertRequirements:
        """Union of the requirements of the matched groups (or `default`)."""
        matched = tuple(g for g in dict.fromkeys(rule_groups) if g in self.groups)
        keys = matched or (DEFAULT_GROUP,)
        checks: dict[RequiredCheck, None] = {}
        sources: dict[EventDataset, None] = {}
        for key in keys:
            checks.update(dict.fromkeys(self.groups[key].checks))
            sources.update(dict.fromkeys(self.groups[key].sources))
        ordered = sorted(checks, key=lambda c: (c.tool, str(c.source or "")))
        return AlertRequirements(keys, tuple(ordered), tuple(sorted(sources)))
