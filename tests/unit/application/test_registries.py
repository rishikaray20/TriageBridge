from __future__ import annotations

from datetime import timedelta

import pytest
from pydantic import BaseModel, Field

from tests.builders import T0, alert
from tests.fakes_ledger import InMemoryLedger
from triagebench.application.strategies.registry import StrategyRegistry, StrategySpec
from triagebench.application.tools.registry import ToolRegistry
from triagebench.domain.alert import Alert
from triagebench.domain.errors import ConfigurationError, InvariantViolationError
from triagebench.domain.investigation import InvestigationContext, ToolResult
from triagebench.domain.llm import ToolCall
from triagebench.domain.query import QueryStatus
from triagebench.domain.triage import TriageDecision, TriageOutcome
from triagebench.ports.strategy import RunContext

pytestmark = pytest.mark.unit


class EchoInput(BaseModel):
    """Arguments of the echo tool."""

    text: str = Field(min_length=1)


class EchoTool:
    """Returns its argument."""

    name = "echo"
    description = "Echo the text back."
    input_model: type[BaseModel] = EchoInput

    def run(self, arguments: BaseModel, context: InvestigationContext) -> ToolResult:  # noqa: ARG002
        assert isinstance(arguments, EchoInput)
        return ToolResult(self.name, QueryStatus.HIT, arguments.text, row_count=1)


CONTEXT = InvestigationContext(alert(at=T0 + timedelta(hours=1)))


class TestToolRegistry:
    def test_specs_and_execution(self) -> None:
        registry = ToolRegistry([EchoTool()])
        (spec,) = registry.specs()
        assert spec.name == "echo"
        assert "text" in spec.parameters["properties"]  # type: ignore[operator]
        result = registry.execute(ToolCall("echo", {"text": "hi"}), CONTEXT)
        assert (result.status, result.text) == (QueryStatus.HIT, "hi")

    def test_misuse_becomes_error_results(self) -> None:
        registry = ToolRegistry([EchoTool()])
        unknown = registry.execute(ToolCall("nope"), CONTEXT)
        assert unknown.status is QueryStatus.ERROR
        assert "unknown tool" in unknown.text
        invalid = registry.execute(ToolCall("echo", {"text": ""}), CONTEXT)
        assert invalid.status is QueryStatus.ERROR
        assert invalid.text.startswith("invalid arguments: text")
        missing = registry.execute(ToolCall("echo", {}), CONTEXT)
        assert "text" in missing.text

    def test_duplicates_and_subsets(self) -> None:
        registry = ToolRegistry([EchoTool()])
        with pytest.raises(ConfigurationError):
            registry.register(EchoTool())
        assert registry.subset(["echo"]).names == ("echo",)
        assert registry.subset([]).names == ()
        with pytest.raises(ConfigurationError):
            registry.subset(["missing"])


class ConstantStrategy:
    """Escalates everything."""

    def __init__(self, name: str, model: str) -> None:
        self.name = name
        self.model = model

    def triage(self, alert: Alert, context: RunContext) -> TriageOutcome:  # noqa: ARG002
        return TriageOutcome(alert.id, TriageDecision.ESCALATE, (), "always", self.name, self.model)


class TestStrategyRegistry:
    def test_build_by_name(self) -> None:
        registry = StrategyRegistry([StrategySpec("all", "constant", {"x": [1]})])
        registry.register("constant", lambda spec, model: ConstantStrategy(spec.name, model))
        strategy = registry.build("all", "m1")
        assert (strategy.name, strategy.model) == ("all", "m1")
        assert registry.names == ("all",)
        assert registry.spec("all").params["x"] == (1,)
        outcome = strategy.triage(alert(), RunContext("r", InMemoryLedger()))
        assert outcome.decision is TriageDecision.ESCALATE

    def test_variant_overrides_params_and_renames(self) -> None:
        seen: list[StrategySpec] = []

        def factory(spec: StrategySpec, model: str) -> ConstantStrategy:
            seen.append(spec)
            return ConstantStrategy(spec.name, model)

        registry = StrategyRegistry([StrategySpec("react", "k", {"max_steps": 8, "x": 1})])
        registry.register("k", factory)
        strategy = registry.variant("react", "m", {"max_steps": 4}, label="react-steps4")
        assert (strategy.name, strategy.model) == ("react-steps4", "m")
        assert dict(seen[-1].params) == {"max_steps": 4, "x": 1}
        assert registry.variant("react", "m", {}).name == "react"
        assert registry.spec("react").params["max_steps"] == 8
        with pytest.raises(ConfigurationError):
            registry.variant("missing", "m", {})
        with pytest.raises(ConfigurationError):
            StrategyRegistry([StrategySpec("a", "nokind")]).variant("a", "m", {})

    def test_errors(self) -> None:
        spec = StrategySpec("a", "k")
        with pytest.raises(ConfigurationError):
            StrategyRegistry([spec, spec])
        registry = StrategyRegistry([spec])
        with pytest.raises(ConfigurationError):
            registry.build("missing", "m")
        with pytest.raises(ConfigurationError):
            registry.build("a", "m")
        registry.register("k", lambda s, m: ConstantStrategy(s.name, m))
        with pytest.raises(ConfigurationError):
            registry.register("k", lambda s, m: ConstantStrategy(s.name, m))
        with pytest.raises(InvariantViolationError):
            StrategySpec(" ", "k")
