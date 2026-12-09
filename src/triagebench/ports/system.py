"""Ports for the local lab, environment probes, progress, checkpoints and stores."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol


@dataclass(frozen=True, slots=True)
class ToolStatus:
    """Result of probing one required tool."""

    name: str
    found: bool
    version: str = ""
    hint: str = ""


class ToolProbe(Protocol):
    """Detects whether one tool is installed and its version."""

    def probe(self) -> ToolStatus:
        """Return the tool's status; never raises for a missing tool."""
        ...


@dataclass(frozen=True, slots=True)
class ServiceHealth:
    """Health of one lab service."""

    name: str
    healthy: bool
    detail: str = ""


class LabController(Protocol):
    """Starts, stops and inspects the local lab stack."""

    def up(self, *, with_dashboards: bool) -> None:
        """Start the stack and wait until it is healthy."""
        ...

    def down(self) -> None:
        """Stop the stack, keeping data volumes."""
        ...

    def status(self) -> tuple[ServiceHealth, ...]:
        """Report the health of each service."""
        ...


class ProgressSink(Protocol):
    """Receives progress updates from long-running use cases."""

    def update(self, task: str, done: int, total: int | None = None) -> None:
        """Report that `done` units of `task` are complete."""
        ...


class CheckpointStore(Protocol):
    """Remembers completed units of work so interrupted runs can resume."""

    def is_done(self, namespace: str, key: str) -> bool:
        """True if `key` was marked done in `namespace`."""
        ...

    def mark_done(self, namespace: str, key: str) -> None:
        """Mark `key` done in `namespace`."""
        ...

    def reset(self, namespace: str) -> None:
        """Forget every key in `namespace`."""
        ...


class CheckState(StrEnum):
    """Outcome of one environment-doctor check."""

    PASS = "pass"  # noqa: S105 - a check outcome, not a password
    WARN = "warn"
    FAIL = "fail"


@dataclass(frozen=True, slots=True)
class DoctorCheck:
    """One environment-doctor finding, with a fix hint when it is not a pass."""

    name: str
    state: CheckState
    detail: str
    hint: str = ""


class DoctorProbe(Protocol):
    """Checks one precondition for timed LLM runs (memory, VM cap, services)."""

    def check(self) -> DoctorCheck:
        """Return the finding; never raises for an unhealthy or unreachable service."""
        ...
