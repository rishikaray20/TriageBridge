"""Shared helpers for strategy tests: stub tools, a manual clock, strategy builders."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from tests.builders import WEB, alert
from tests.fakes_ledger import InMemoryLedger
from tests.fakes_llm import FakeChatModel, Step
from triagebench.adapters.prompts.jinja import JinjaPromptRenderer
from triagebench.application.strategies.checklist import (
    Checklist,
    GroupRequirements,
    RequiredCheck,
)
from triagebench.application.strategies.llm_factory import (
    LlmStrategyDeps,
    register_llm_strategies,
)
from triagebench.application.strategies.registry import StrategyRegistry, StrategySpec
from triagebench.application.tools.registry import ToolRegistry
from triagebench.domain.alert import Alert
from triagebench.domain.investigation import InvestigationContext, ToolResult
from triagebench.domain.ledger import EntryKind, LedgerEntry
from triagebench.domain.llm import GenerationParams
from triagebench.domain.query import QueryStatus
from triagebench.domain.telemetry import EventDataset
from triagebench.domain.time import TimeWindow
from triagebench.domain.triage import TriageOutcome
from triagebench.ports.strategy import RunContext, TriageStrategy

PROMPTS = Path(__file__).resolve().parents[4] / "prompts"
ALERT = alert()
AUTH = EventDataset.AUTH


class _Args(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = ""


def coverage_result(
    host: str = WEB.name,
    sources: tuple[EventDataset, ...] = (AUTH,),
    window: TimeWindow | None = None,
) -> ToolResult:
    """A check_coverage HIT verifying `sources` for `host`."""
    span = window or TimeWindow.around(ALERT.timestamp, timedelta(hours=2), timedelta(hours=1))
    return ToolResult(
        tool="check_coverage",
        status=QueryStatus.HIT,
        text=f"coverage complete for {host}",
        row_count=1,
        window=span,
        host=host,
        sources=sources,
        coverage_verified=sources,
    )


def result(
    tool: str,
    status: QueryStatus = QueryStatus.HIT,
    sources: tuple[EventDataset, ...] = (),
    text: str = "",
    *,
    derived: bool = False,
) -> ToolResult:
    """A tool result with the given status (HITs report one row)."""
    return ToolResult(
        tool=tool,
        status=status,
        text=text or f"{tool} output",
        row_count=1 if status is QueryStatus.HIT else 0,
        sources=sources,
        derived=derived,
    )


@dataclass
class StubTool:
    """An `InvestigationTool` returning a fixed or computed result."""

    name: str
    output: ToolResult | Callable[[], ToolResult] | None = None
    description: str = "stub tool"
    calls: list[BaseModel] = field(default_factory=list)

    @property
    def input_model(self) -> type[BaseModel]:
        """Accepts an optional `query` string only."""
        return _Args

    def run(self, arguments: BaseModel, context: InvestigationContext) -> ToolResult:  # noqa: ARG002
        """Return the configured result."""
        self.calls.append(arguments)
        if self.output is None:
            return result(self.name)
        return self.output() if callable(self.output) else self.output


def default_tools() -> list[StubTool]:
    """The eight tool names with benign default outputs."""
    return [
        StubTool("check_coverage", coverage_result()),
        StubTool("search_events", result("search_events", sources=(AUTH,))),
        StubTool("count_events", result("count_events", sources=(AUTH,))),
        StubTool("entity_timeline", result("entity_timeline")),
        StubTool("logon_timeline", result("logon_timeline", sources=(AUTH,))),
        StubTool("process_tree", result("process_tree")),
        StubTool("related_alerts", result("related_alerts")),
        StubTool("enrich_entity", result("enrich_entity", text="known admin workstation")),
    ]


def checklist() -> Checklist:
    """Group sshd needs logon_timeline, default needs search_events; both need auth coverage."""
    return Checklist(
        version=1,
        positive_evidence_tools=frozenset({"logon_timeline", "enrich_entity", "search_events"}),
        groups={
            "sshd": GroupRequirements((RequiredCheck("logon_timeline"),), (AUTH,)),
            "default": GroupRequirements((RequiredCheck("search_events"),), (AUTH,)),
        },
    )


class ManualClock:
    """A monotonic clock that advances only when told (or by `tick` per read)."""

    def __init__(self, tick: float = 0.0) -> None:
        self.now = 0.0
        self.tick = tick

    def __call__(self) -> float:
        value = self.now
        self.now += self.tick
        return value


def wall() -> datetime:
    """A fixed wall clock."""
    return datetime(2030, 3, 2, tzinfo=UTC)


@dataclass
class Harness:
    """A strategy wired to a fake model, stub tools and an in-memory ledger."""

    strategy: TriageStrategy
    model: FakeChatModel
    ledger: InMemoryLedger
    tools: list[StubTool]

    def run(self, target: Alert = ALERT) -> TriageOutcome:
        """Triage `target` once."""
        return self.strategy.triage(target, RunContext("run-1", self.ledger))

    def kinds(self) -> list[EntryKind]:
        """Ledger entry kinds in order."""
        return [entry.kind for entry in self.ledger.entries]

    def entries(self, kind: EntryKind) -> list[LedgerEntry]:
        """Ledger entries of one kind."""
        return [entry for entry in self.ledger.entries if entry.kind is kind]


def build(
    kind: str,
    script: Sequence[Step],
    params: Mapping[str, object] | None = None,
    tools: list[StubTool] | None = None,
    clock: ManualClock | None = None,
) -> Harness:
    """Build strategy `kind` through `register_llm_strategies` and the registry."""
    model = FakeChatModel(script)
    stubs = tools if tools is not None else default_tools()
    deps = LlmStrategyDeps(
        chat_model=lambda _name: model,
        tools=ToolRegistry(stubs),
        renderer=JinjaPromptRenderer(PROMPTS),
        checklist=checklist(),
        params=GenerationParams(),
        clock=clock or ManualClock(),
        wall_clock=wall,
    )
    registry = StrategyRegistry([StrategySpec(kind, kind, dict(params or {}))])
    register_llm_strategies(registry, deps)
    return Harness(registry.build(kind, "fake-model"), model, InMemoryLedger(), stubs)
