"""How tool results are shown to the model: the full view or a coverage-blind ablation.

The negative-evidence rule (ADR 0014) depends on the model seeing two kinds of empty result:
`empty_with_coverage` (absence is meaningful) and `empty_no_coverage` (absence proves
nothing). The coverage-blind view removes that distinction from everything the model reads:
both statuses are shown as plain `empty` and their explanatory text (which states whether
coverage was complete) is replaced by a neutral line. The gate is plain code and always sees
the real statuses; only what the model reads changes.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from triagebench.domain.investigation import ToolResult

BLIND_EMPTY_STATUS = "empty"
BLIND_EMPTY_TEXT = "No results."


class StatusView(StrEnum):
    """Configured result view (strategy param `status_view`)."""

    FULL = "full"
    COVERAGE_BLIND = "coverage_blind"


@dataclass(frozen=True, slots=True)
class ShownResult:
    """The status and text of a tool result as the model sees them."""

    status: str
    text: str


class ResultView(Protocol):
    """Turns a tool result into what the model is shown."""

    @property
    def name(self) -> StatusView:
        """The configured view this implements (for the ledger)."""
        ...

    def show(self, result: ToolResult) -> ShownResult:
        """Status and text of `result` as the model sees them."""
        ...


class FullView:
    """Shows real statuses and the tools' own text (the default)."""

    @property
    def name(self) -> StatusView:
        """`full`."""
        return StatusView.FULL

    def show(self, result: ToolResult) -> ShownResult:
        """The result unchanged."""
        return ShownResult(str(result.status), result.text)


class CoverageBlindView:
    """Shows both empty statuses as `empty`, without any coverage explanation."""

    @property
    def name(self) -> StatusView:
        """`coverage_blind`."""
        return StatusView.COVERAGE_BLIND

    def show(self, result: ToolResult) -> ShownResult:
        """Empty results become `empty` / `No results.`; others are unchanged."""
        if result.status.is_empty:
            return ShownResult(BLIND_EMPTY_STATUS, BLIND_EMPTY_TEXT)
        return ShownResult(str(result.status), result.text)


FULL_VIEW: ResultView = FullView()


def view_for(status_view: StatusView) -> ResultView:
    """The view implementing `status_view`."""
    return CoverageBlindView() if status_view is StatusView.COVERAGE_BLIND else FULL_VIEW
