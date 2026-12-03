"""Numbered investigation steps: what the model can cite in its decision."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

from triagebench.domain.errors import InvariantViolationError
from triagebench.domain.frozen import freeze_mapping
from triagebench.domain.investigation import ToolResult


@dataclass(frozen=True, slots=True)
class InvestigationStep:
    """One executed tool call, numbered from 1 within an investigation."""

    number: int
    result: ToolResult
    # The arguments the model sent (JSON, frozen on construction).
    arguments: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        """Steps are numbered from 1."""
        if self.number < 1:
            raise InvariantViolationError("step numbers start at 1")
        object.__setattr__(self, "arguments", freeze_mapping(self.arguments))

    @property
    def tool(self) -> str:
        """The tool that produced the result."""
        return self.result.tool
