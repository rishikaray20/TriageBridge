r"""Escaping for text that reaches Markdown and LaTeX output (ADR 0025).

Rationales, tool summaries, alert ids and ledger paths can carry attacker-written text (a
log line quoted by the model). In a report such text must render as text: it must not
open a link, an image, raw HTML, a heading or a table cell, and in LaTeX it must not run a
command (`\input{/etc/passwd}`, `\write18`). Every renderer passes untrusted strings through
these functions; numbers and fixed labels do not need them.
"""

from __future__ import annotations

# CommonMark backslash escapes apply to ASCII punctuation; these are the ones that can
# start markup inside a line or a table cell (emphasis, code, links and images, strike-
# through, cell breaks). Line-start markers (`#`, `-`, `1.`, `>`) cannot fire because the
# text is flattened to one line and always follows a fixed prefix. `<`, `>` and `&` become
# entities because a backslash does not stop raw HTML in every renderer.
_MARKDOWN_SPECIAL = frozenset("\\`*_[]|~")
_MARKDOWN_ENTITIES = {"<": "&lt;", ">": "&gt;", "&": "&amp;"}

# The ten LaTeX special characters, replaced with commands that print them.
_LATEX = {
    "\\": r"\textbackslash{}",
    "&": r"\&",
    "%": r"\%",
    "$": r"\$",
    "#": r"\#",
    "_": r"\_",
    "{": r"\{",
    "}": r"\}",
    "~": r"\textasciitilde{}",
    "^": r"\textasciicircum{}",
}


def _one_line(text: str) -> str:
    return " ".join(text.split())


def markdown_text(text: str) -> str:
    """`text` on one line, safe as Markdown prose or a table cell."""
    out: list[str] = []
    for char in _one_line(text):
        if char in _MARKDOWN_ENTITIES:
            out.append(_MARKDOWN_ENTITIES[char])
        elif char in _MARKDOWN_SPECIAL:
            out.append("\\" + char)
        else:
            out.append(char)
    return "".join(out)


def markdown_code(text: str, *, in_table: bool = False) -> str:
    """`text` on one line as an inline code span that no backtick inside can close.

    CommonMark: a code span opened by N backticks ends only at a run of exactly N, so the
    fence is one longer than the longest run inside; padding spaces keep a leading or
    trailing backtick apart from the fence. In a table (`in_table`) a `|` is escaped because
    GFM splits table cells before it parses code spans.
    """
    flat = _one_line(text)
    if in_table:
        flat = flat.replace("|", "\\|")
    fence = "`" * (_longest_backtick_run(flat) + 1)
    pad = " " if flat.startswith("`") or flat.endswith("`") else ""
    return f"{fence}{pad}{flat}{pad}{fence}"


def _longest_backtick_run(text: str) -> int:
    longest = current = 0
    for char in text:
        current = current + 1 if char == "`" else 0
        longest = max(longest, current)
    return longest


def latex_text(text: str) -> str:
    """`text` on one line with every LaTeX special character printed literally."""
    return "".join(_LATEX.get(char, char) for char in _one_line(text))
