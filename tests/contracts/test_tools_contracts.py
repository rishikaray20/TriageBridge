"""Every investigation tool, and the tool fakes, honour their contracts."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

import pytest

from tests.contracts.tools import (
    BACKEND_DOWN,
    AlertSearchContract,
    InvestigationToolContract,
    MakeAlertSearch,
    MakeQuery,
    TelemetryQueryContract,
)
from tests.fakes_tools import FakeAlertSearch, FakeCoverageInspector, FakeTelemetryQuery, tool_world
from triagebench.domain.alert import Alert
from triagebench.domain.investigation import InvestigationContext
from triagebench.domain.telemetry import TelemetryEvent
from triagebench.ports.alerts import AlertSearch
from triagebench.ports.telemetry import TelemetryQuery
from triagebench.ports.tools import InvestigationTool

pytestmark = pytest.mark.unit


class TestFakeTelemetryQuery(TelemetryQueryContract):
    @pytest.fixture
    def make_query(self) -> MakeQuery:
        def make(events: Sequence[TelemetryEvent]) -> TelemetryQuery:
            return FakeTelemetryQuery(events, FakeCoverageInspector(events))

        return make


class TestFakeAlertSearch(AlertSearchContract):
    @pytest.fixture
    def make_alert_search(self) -> MakeAlertSearch:
        def make(alerts: Sequence[Alert]) -> AlertSearch:
            return FakeAlertSearch(alerts)

        return make


ARGUMENTS: dict[str, Mapping[str, object]] = {
    "search_events": {"host": "web-1"},
    "count_events": {"field": "event.action"},
    "entity_timeline": {"host": "web-1"},
    "logon_timeline": {"user": "root"},
    "process_tree": {"process": "sshd"},
    "related_alerts": {"all_hosts": True},
    "check_coverage": {},
    "enrich_entity": {"entity": "web-1"},
}


@pytest.fixture(params=sorted(ARGUMENTS))
def tool_name(request: pytest.FixtureRequest) -> str:
    return str(request.param)


class TestEveryTool(InvestigationToolContract):
    @pytest.fixture
    def context(self) -> InvestigationContext:
        return tool_world().context

    @pytest.fixture
    def tool(self, tool_name: str) -> InvestigationTool:
        return tool_world().tool(tool_name)

    @pytest.fixture
    def failing_tool(self, tool_name: str) -> InvestigationTool:
        world = tool_world()
        world.fail_all(BACKEND_DOWN)
        return world.tool(tool_name)

    @pytest.fixture
    def tiny_tool(self, tool_name: str) -> InvestigationTool:
        return tool_world(max_rows=1000, max_chars=self.TINY_BUDGET).tool(tool_name)

    @pytest.fixture
    def arguments(self, tool_name: str) -> Mapping[str, object]:
        return ARGUMENTS[tool_name]


def test_every_default_tool_has_contract_arguments() -> None:
    assert {tool.name for tool in tool_world().tools} == set(ARGUMENTS)
