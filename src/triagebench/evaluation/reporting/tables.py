"""A report table and its Markdown and LaTeX (booktabs) renderings.

Cells hold plain text. Configuration labels, model names and ids come from specs and the
results store, so both renderers escape every cell (`evaluation/escape.py`, ADR 0025).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from triagebench.domain.errors import InvariantViolationError
from triagebench.evaluation.escape import latex_text, markdown_text

# Names become file names and LaTeX labels, which are not escaped.
_SAFE_NAME = re.compile(r"[A-Za-z0-9_-]+")


@dataclass(frozen=True, slots=True)
class Table:
    """A titled table; `numeric[i]` right-aligns column i."""

    name: str
    caption: str
    columns: tuple[str, ...]
    rows: tuple[tuple[str, ...], ...]
    numeric: tuple[bool, ...]

    def __post_init__(self) -> None:
        """A safe name; every row and the alignment match the columns."""
        if not _SAFE_NAME.fullmatch(self.name):
            raise InvariantViolationError(f"table name {self.name!r} must be [A-Za-z0-9_-]")
        width = len(self.columns)
        if len(self.numeric) != width or any(len(row) != width for row in self.rows):
            raise InvariantViolationError(f"table {self.name}: rows must have {width} cells")


def markdown_table(table: Table) -> str:
    """GitHub-flavoured Markdown table (no caption; the report adds a heading)."""
    header = "| " + " | ".join(markdown_text(c) for c in table.columns) + " |"
    rule = "|" + "|".join("---:" if n else "---" for n in table.numeric) + "|"
    body = ["| " + " | ".join(markdown_text(cell) for cell in row) + " |" for row in table.rows]
    return "\n".join([header, rule, *body])


def latex_table(table: Table, label_prefix: str) -> str:
    """A `table` float with a booktabs `tabular`, caption and `tab:<prefix>-<name>` label."""
    if not _SAFE_NAME.fullmatch(label_prefix):
        raise InvariantViolationError(f"label prefix {label_prefix!r} must be [A-Za-z0-9_-]")
    spec = "".join("r" if n else "l" for n in table.numeric)
    lines = [
        r"\begin{table}[t]",
        r"\centering",
        rf"\caption{{{latex_text(table.caption)}}}",
        rf"\label{{tab:{label_prefix}-{table.name}}}",
        rf"\begin{{tabular}}{{{spec}}}",
        r"\toprule",
        " & ".join(latex_text(c) for c in table.columns) + r" \\",
        r"\midrule",
        *(" & ".join(latex_text(cell) for cell in row) + r" \\" for row in table.rows),
        r"\bottomrule",
        r"\end{tabular}",
        r"\end{table}",
    ]
    return "\n".join(lines)
