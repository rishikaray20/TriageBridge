"""The tool registry: validates model tool calls and runs the matching tool.

Open for extension: a new tool is a new `InvestigationTool` class registered here; the
registry, the tool loop and the strategies stay unchanged.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import replace

from pydantic import ValidationError

from triagebench.application.tools.normalize import ArgumentNormalizer
from triagebench.domain.errors import ConfigurationError
from triagebench.domain.experiment import canonical_hash
from triagebench.domain.frozen import thaw
from triagebench.domain.investigation import InvestigationContext, ToolResult
from triagebench.domain.llm import ToolCall, ToolSpec
from triagebench.domain.query import QueryStatus
from triagebench.ports.tools import InvestigationTool


class ToolRegistry:
    """Holds tools by name and turns `ToolCall`s into `ToolResult`s without raising.

    With a `normalizer`, meaning-preserving argument mistakes are repaired before validation
    and each repair is reported in `ToolResult.coercions`; without one, validation is strict.
    """

    def __init__(
        self,
        tools: Iterable[InvestigationTool] = (),
        normalizer: ArgumentNormalizer | None = None,
    ) -> None:
        """Register `tools` in order; repair arguments with `normalizer` if given."""
        self._normalizer = normalizer
        self._tools: dict[str, InvestigationTool] = {}
        for tool in tools:
            self.register(tool)

    def register(self, tool: InvestigationTool) -> None:
        """Add a tool; names must be unique.

        Raises:
            ConfigurationError: If a tool with the same name is registered.
        """
        if tool.name in self._tools:
            msg = f"tool {tool.name!r} is already registered"
            raise ConfigurationError(msg)
        self._tools[tool.name] = tool

    @property
    def names(self) -> tuple[str, ...]:
        """Registered tool names in registration order."""
        return tuple(self._tools)

    def subset(self, names: Iterable[str]) -> ToolRegistry:
        """A registry with only the named tools (strategies may restrict their tools).

        Raises:
            ConfigurationError: If a name is not registered.
        """
        wanted = tuple(names)
        unknown = sorted(set(wanted) - set(self._tools))
        if unknown:
            msg = f"unknown tools {unknown}; registered: {list(self._tools)}"
            raise ConfigurationError(msg)
        return ToolRegistry((self._tools[name] for name in wanted), self._normalizer)

    def specs(self) -> tuple[ToolSpec, ...]:
        """Tool specs (name, description, JSON Schema) to offer to the model."""
        return tuple(
            ToolSpec(tool.name, tool.description, tool.input_model.model_json_schema())
            for tool in self._tools.values()
        )

    def fingerprint(self) -> str:
        """SHA-256 of every tool's name, description and argument schema (ADR 0021).

        Tool descriptions and schemas are part of every request; the environment capture
        records this hash so a description change is visible as a new toolset.
        """
        return canonical_hash(
            [
                {"name": s.name, "description": s.description, "parameters": thaw(s.parameters)}
                for s in self.specs()
            ]
        )

    def execute(self, call: ToolCall, context: InvestigationContext) -> ToolResult:
        """Validate the call's arguments and run the tool.

        Unknown tools and invalid arguments become ERROR results that tell the model what
        went wrong, so tool misuse is recorded as data instead of crashing the run.
        """
        tool = self._tools.get(call.name)
        if tool is None:
            return _error(call.name, f"unknown tool {call.name!r}; available: {self.names}")
        raw: dict[str, object] = dict(call.arguments)
        coercions: tuple[str, ...] = ()
        if self._normalizer is not None:
            repaired = self._normalizer.normalize(raw, tool.input_model.model_json_schema())
            raw, coercions = repaired.arguments, repaired.coercions
        try:
            arguments = tool.input_model.model_validate(raw)
        except ValidationError as exc:
            problems = "; ".join(
                f"{'.'.join(str(p) for p in err['loc']) or 'arguments'}: {err['msg']}"
                for err in exc.errors()
            )
            result = _error(tool.name, f"invalid arguments: {problems}")
        else:
            result = tool.run(arguments, context)
        return replace(result, coercions=coercions) if coercions else result


def _error(tool: str, message: str) -> ToolResult:
    return ToolResult(
        tool=tool or "unknown", status=QueryStatus.ERROR, text=message, detail=message
    )
