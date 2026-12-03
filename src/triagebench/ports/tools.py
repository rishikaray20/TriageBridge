"""Ports for investigation tools and the offline asset directory.

Tool input schemas are pydantic models: they are the edge where model-generated JSON enters
the system (ADR 0013). Tools depend only on `TelemetryQuery`, `CoverageInspector`,
`AlertSearch` and `AssetDirectory`; none of them can reach ground truth (import-linter).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from pydantic import BaseModel

from triagebench.domain.investigation import InvestigationContext, ToolResult


class InvestigationTool(Protocol):
    """One investigation capability offered to agents."""

    @property
    def name(self) -> str:
        """Unique tool name the model calls."""
        ...

    @property
    def description(self) -> str:
        """What the tool does, for the model."""
        ...

    @property
    def input_model(self) -> type[BaseModel]:
        """The pydantic model that validates the tool's arguments."""
        ...

    def run(self, arguments: BaseModel, context: InvestigationContext) -> ToolResult:
        """Execute with validated `arguments` inside the context's time bounds.

        Never raises for backend failures: those become an ERROR result.
        """
        ...


@dataclass(frozen=True, slots=True)
class AssetInfo:
    """Offline facts about a host or address (from the scenario documentation)."""

    name: str
    role: str
    zone: str = ""
    ip: str | None = None


class AssetDirectory(Protocol):
    """Looks up documented assets of a scenario. No network calls."""

    def lookup(self, scenario_id: str, host_or_ip: str) -> AssetInfo | None:
        """Return the asset with this host name or IP, or None if undocumented."""
        ...
