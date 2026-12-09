"""Lenient tool-argument repair (ADR 0017) and its effect in the tool registry."""

from __future__ import annotations

from datetime import timedelta

import pytest
from pydantic import BaseModel, Field

from tests.builders import T0, alert
from triagebench.application.tools.normalize import ArgumentNormalizer
from triagebench.application.tools.registry import ToolRegistry
from triagebench.domain.investigation import InvestigationContext, ToolResult
from triagebench.domain.llm import ToolCall
from triagebench.domain.query import QueryStatus

pytestmark = pytest.mark.unit

CONTEXT = InvestigationContext(alert(at=T0 + timedelta(hours=1)))


class ScopedInput(BaseModel):
    """A host and an optional list, like check_coverage."""

    host: str | None = Field(default=None)
    sources: list[str] | None = Field(default=None, min_length=1)
    tags: list[str] = Field(default_factory=list)


class ScopedTool:
    """Echoes the validated host and sources."""

    name = "scoped"
    description = "Echo host and sources."
    input_model: type[BaseModel] = ScopedInput

    def run(self, arguments: BaseModel, context: InvestigationContext) -> ToolResult:  # noqa: ARG002
        assert isinstance(arguments, ScopedInput)
        text = f"{arguments.host}|{','.join(arguments.sources or [])}"
        return ToolResult(self.name, QueryStatus.HIT, text, row_count=1)


SCHEMA = ScopedInput.model_json_schema()
NORMALIZER = ArgumentNormalizer()


class TestArgumentNormalizer:
    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            ('["system.auth"]', ["system.auth"]),
            ("['a', 'b']", ["a", "b"]),
            ("[]", []),
        ],
    )
    def test_json_strings_become_lists(self, value: str, expected: list[str]) -> None:
        result = NORMALIZER.normalize({"sources": value}, SCHEMA)
        assert result.arguments["sources"] == expected
        assert result.coercions == ("sources: parsed a JSON string into a list",)

    def test_plain_array_fields_are_also_repaired(self) -> None:
        result = NORMALIZER.normalize({"tags": '["x"]'}, SCHEMA)
        assert result.arguments["tags"] == ["x"]

    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            ("mail (172.19.130.4)", "mail"),
            ("intranet_server(10.143.2.4)", "intranet_server"),
            (" web-1 ( fe80::1 ) ", "web-1"),
        ],
    )
    def test_host_ip_suffix_is_dropped(self, value: str, expected: str) -> None:
        result = NORMALIZER.normalize({"host": value}, SCHEMA)
        assert result.arguments["host"] == expected
        assert result.coercions[0].startswith("host: dropped the IP suffix")

    @pytest.mark.parametrize(
        "arguments",
        [
            {"sources": "system.auth"},
            {"sources": '{"a": 1}'},
            {"sources": ["ok"]},
            {"host": "mail"},
            {"host": "two words (1.2.3.4)"},
            {"host": "mail (not-an-ip)"},
            {"other": '["x"]'},
            {},
        ],
    )
    def test_everything_else_is_left_alone(self, arguments: dict[str, object]) -> None:
        result = NORMALIZER.normalize(arguments, SCHEMA)
        assert result.arguments == arguments
        assert result.coercions == ()

    def test_schemas_without_properties(self) -> None:
        assert NORMALIZER.normalize({"x": "[1]"}, {}).coercions == ()
        weird = {"properties": {"x": "not a mapping", "y": {"anyOf": "nope"}}}
        assert NORMALIZER.normalize({"x": "[1]", "y": "[1]"}, weird).coercions == ()


class TestRegistryNormalization:
    CALL = ToolCall("scoped", {"host": "mail (10.0.0.1)", "sources": '["system.auth"]'})

    def test_strict_registry_rejects_the_mistakes(self) -> None:
        result = ToolRegistry([ScopedTool()]).execute(self.CALL, CONTEXT)
        assert result.status is QueryStatus.ERROR
        assert result.coercions == ()

    def test_lenient_registry_repairs_and_reports(self) -> None:
        registry = ToolRegistry([ScopedTool()], ArgumentNormalizer())
        result = registry.execute(self.CALL, CONTEXT)
        assert (result.status, result.text) == (QueryStatus.HIT, "mail|system.auth")
        assert len(result.coercions) == 2

    def test_subset_keeps_the_normalizer(self) -> None:
        registry = ToolRegistry([ScopedTool()], ArgumentNormalizer()).subset(["scoped"])
        assert registry.execute(self.CALL, CONTEXT).status is QueryStatus.HIT

    def test_repairs_are_reported_even_when_validation_still_fails(self) -> None:
        registry = ToolRegistry([ScopedTool()], ArgumentNormalizer())
        call = ToolCall("scoped", {"host": "mail (10.0.0.1)", "sources": "[]"})
        result = registry.execute(call, CONTEXT)
        assert result.status is QueryStatus.ERROR
        assert len(result.coercions) == 2

    def test_clean_calls_report_no_repairs(self) -> None:
        registry = ToolRegistry([ScopedTool()], ArgumentNormalizer())
        result = registry.execute(ToolCall("scoped", {"host": "mail"}), CONTEXT)
        assert result.coercions == ()


class TestSingularAlias:
    @pytest.mark.parametrize(
        ("value", "expected"),
        [("apache.access", ["apache.access"]), (["a", "b"], ["a", "b"]), ('["x"]', ["x"])],
    )
    def test_source_becomes_sources(self, value: object, expected: list[str]) -> None:
        # Regression (gate pilot): 22 of 34 argument errors were `source` for `sources`.
        result = NORMALIZER.normalize({"source": value}, SCHEMA)
        assert result.arguments == {"sources": expected}
        assert result.coercions == ("source: renamed to sources (a list)",)

    def test_given_list_is_never_overwritten(self) -> None:
        result = NORMALIZER.normalize({"source": "x", "sources": ["y"]}, SCHEMA)
        assert result.arguments == {"source": "x", "sources": ["y"]}
        assert result.coercions == ()

    def test_schema_without_the_list_or_with_the_alias_is_left_alone(self) -> None:
        no_list = {"properties": {"host": {"type": "string"}}}
        assert NORMALIZER.normalize({"source": "x"}, no_list).coercions == ()
        both = {"properties": {"source": {"type": "string"}, "sources": {"type": "array"}}}
        assert NORMALIZER.normalize({"source": "x"}, both).coercions == ()
        assert NORMALIZER.normalize({"source": "x"}, {"properties": []}).coercions == ()

    def test_ambiguous_names_are_not_guessed(self) -> None:
        # `entity` could be a host or a user: validation must reject it.
        result = NORMALIZER.normalize({"entity": "10.0.0.1"}, SCHEMA)
        assert result.arguments == {"entity": "10.0.0.1"}
        assert result.coercions == ()

    def test_repairs_are_counted_in_order(self) -> None:
        result = NORMALIZER.normalize({"source": "a", "host": "mail (10.0.0.1)"}, SCHEMA)
        assert result.arguments == {"sources": ["a"], "host": "mail"}
        assert len(result.coercions) == 2

    def test_custom_rule_set(self) -> None:
        assert ArgumentNormalizer(()).normalize({"source": "a"}, SCHEMA).coercions == ()
