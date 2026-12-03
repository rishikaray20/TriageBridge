"""Port for rendering versioned prompt templates."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True, slots=True)
class RenderedPrompt:
    """A rendered template and the version written to the ledger (`name@version`)."""

    text: str
    template: str
    version: str

    @property
    def template_version(self) -> str:
        """`name@version`, the value stored in ledger entries."""
        return f"{self.template}@{self.version}"


class PromptRenderer(Protocol):
    """Renders templates from the prompts directory; never builds prompts from code strings."""

    def render(self, template: str, variables: Mapping[str, object]) -> RenderedPrompt:
        """Render `template` (for example `react/system`) with `variables`."""
        ...
