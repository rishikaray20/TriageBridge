"""Use case: check that the required local tools are installed."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from triagebench.ports.system import ToolProbe, ToolStatus


@dataclass(frozen=True, slots=True)
class EnvironmentReport:
    """Status of every probed tool."""

    tools: tuple[ToolStatus, ...]

    @property
    def all_found(self) -> bool:
        """True if every tool was found."""
        return all(tool.found for tool in self.tools)

    @property
    def missing(self) -> tuple[ToolStatus, ...]:
        """Tools that were not found, with install hints."""
        return tuple(tool for tool in self.tools if not tool.found)


class EnvironmentCheckService:
    """Runs every configured tool probe."""

    def __init__(self, probes: Sequence[ToolProbe]) -> None:
        """Wire the probes to run."""
        self._probes = probes

    def check(self) -> EnvironmentReport:
        """Probe all tools and return the combined report."""
        return EnvironmentReport(tuple(probe.probe() for probe in self._probes))
