"""Markdown and LaTeX escaping of untrusted report text (ADR 0025)."""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from triagebench.evaluation.escape import latex_text, markdown_code, markdown_text

pytestmark = pytest.mark.unit


class TestMarkdownText:
    @pytest.mark.parametrize(
        ("raw", "safe"),
        [
            ("[click](http://evil)", r"\[click\](http://evil)"),
            ("![x](http://evil/p.png)", r"!\[x\](http://evil/p.png)"),
            ("<script>alert(1)</script>", "&lt;script&gt;alert(1)&lt;/script&gt;"),
            ("a | b", r"a \| b"),
            ("**bold** _it_ ~~s~~ `code`", r"\*\*bold\*\* \_it\_ \~\~s\~\~ \`code\`"),
            (r"C:\path & more", r"C:\\path &amp; more"),
            ("line one\n## heading\n- item", "line one ## heading - item"),
            ("plain text, 1.5 s.", "plain text, 1.5 s."),
        ],
    )
    def test_escapes_inline_markup(self, raw: str, safe: str) -> None:
        assert markdown_text(raw) == safe

    @given(st.text())
    def test_output_is_one_line_without_raw_html_or_cell_breaks(self, raw: str) -> None:
        safe = markdown_text(raw)
        assert "\n" not in safe
        assert "<" not in safe
        assert "|" not in safe.replace(r"\|", "")


class TestMarkdownCode:
    def test_plain_text_gets_one_backtick(self) -> None:
        assert markdown_code("data/runs/r.jsonl") == "`data/runs/r.jsonl`"

    def test_backticks_inside_cannot_close_the_span(self) -> None:
        assert markdown_code("a``b") == "```a``b```"

    def test_edge_backticks_are_padded(self) -> None:
        assert markdown_code("`x") == "`` `x ``"

    def test_pipe_is_escaped_only_in_tables(self) -> None:
        assert markdown_code("a|b") == "`a|b`"
        assert markdown_code("a|b", in_table=True) == r"`a\|b`"

    @given(st.text())
    def test_fence_is_longer_than_any_run_inside(self, raw: str) -> None:
        code = markdown_code(raw)
        fence = len(code) - len(code.lstrip("`"))
        inner = code[fence:-fence]
        assert "`" * fence not in inner


class TestLatexText:
    def test_specials_print_literally(self) -> None:
        assert latex_text(r"50% & $x_1$ #{a}~^\\") == (
            r"50\% \& \$x\_1\$ \#\{a\}\textasciitilde{}\textasciicircum{}"
            r"\textbackslash{}\textbackslash{}"
        )

    def test_commands_cannot_run(self) -> None:
        assert latex_text(r"\input{/etc/passwd}") == r"\textbackslash{}input\{/etc/passwd\}"

    @given(st.text())
    def test_no_unescaped_specials_remain(self, raw: str) -> None:
        safe = latex_text(raw)
        stripped = (
            safe.replace(r"\textbackslash{}", "")
            .replace(r"\textasciitilde{}", "")
            .replace(r"\textasciicircum{}", "")
        )
        for char in "&%$#_{}":
            stripped = stripped.replace("\\" + char, "")
        assert not set(stripped) & set(r"\&%$#_{}~^")
