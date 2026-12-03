"""Phase 2 query features against a live OpenSearch.

Message text search, `any_of`, `count_by` and `AlertSearch`: the same contracts the fakes
pass.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import timedelta

import pytest

from tests.builders import DB, T0, WEB, alert, scenario
from tests.contracts.tools import (
    AlertSearchContract,
    MakeAlertSearch,
    MakeQuery,
    TelemetryQueryContract,
)
from tests.fakes_tools import tool_world
from triagebench.adapters.opensearch.alerts import OpenSearchAlertStore
from triagebench.adapters.opensearch.coverage import OpenSearchCoverageInspector
from triagebench.adapters.opensearch.gateway import OpenSearchGateway
from triagebench.adapters.opensearch.mappings import IndexNames
from triagebench.adapters.opensearch.telemetry import (
    OpenSearchTelemetryQuery,
    OpenSearchTelemetryWriter,
)
from triagebench.application.tools.defaults import default_tools
from triagebench.application.tools.registry import ToolRegistry
from triagebench.domain.alert import Alert
from triagebench.domain.llm import ToolCall
from triagebench.domain.query import QueryStatus
from triagebench.domain.telemetry import TelemetryEvent
from triagebench.domain.time import TimeWindow
from triagebench.ports.alerts import AlertSearch
from triagebench.ports.telemetry import TelemetryQuery

pytestmark = pytest.mark.integration

LAB = scenario()


def load(
    gateway: OpenSearchGateway, names: IndexNames, events: Sequence[TelemetryEvent]
) -> OpenSearchTelemetryQuery:
    writer = OpenSearchTelemetryWriter(gateway, names)
    writer.prepare(LAB)
    stats = writer.write_events(LAB, events)
    writer.finalize(LAB)
    assert stats.failed == 0
    coverage = OpenSearchCoverageInspector(gateway, names, timedelta(hours=1))
    return OpenSearchTelemetryQuery(gateway, names, coverage)


class TestOpenSearchTelemetryQuery(TelemetryQueryContract):
    @pytest.fixture
    def make_query(self, gateway: OpenSearchGateway, names: IndexNames) -> MakeQuery:
        def make(events: Sequence[TelemetryEvent]) -> TelemetryQuery:
            return load(gateway, names, events)

        return make


class TestOpenSearchAlertSearch(AlertSearchContract):
    @pytest.fixture
    def make_alert_search(self, gateway: OpenSearchGateway, names: IndexNames) -> MakeAlertSearch:
        def make(alerts: Sequence[Alert]) -> AlertSearch:
            store = OpenSearchAlertStore(gateway, names)
            assert store.write_alerts(LAB, alerts) == len(alerts)
            return store

        return make


def test_alert_totals_are_exact_beyond_ten_thousand(
    gateway: OpenSearchGateway, names: IndexNames
) -> None:
    # Package E's GBDT counts recent alerts per host with limit=1; totals must be exact
    # (track_total_hits), host matched by name, and the window half-open [start, end).
    count = 10_050
    alerts = [alert(f"bulk-{n}", at=T0 + timedelta(seconds=n), line=n + 1) for n in range(count)]
    alerts.append(alert("on-db", at=T0 + timedelta(seconds=5), host=DB, line=count + 1))
    store = OpenSearchAlertStore(gateway, names)
    assert store.write_alerts(LAB, alerts) == count + 1
    end = T0 + timedelta(seconds=count - 1)  # the last web-1 alert lies exactly at `end`
    result = store.search_alerts("lab", TimeWindow(T0, end), host=WEB.name, limit=1)
    assert (len(result.alerts), result.total) == (1, count - 1)
    assert result.alerts[0].id == "bulk-0"
    on_db = store.search_alerts("lab", TimeWindow(T0, end), host=DB.name, limit=1)
    assert on_db.total == 1


def test_tools_over_the_real_adapters(gateway: OpenSearchGateway, names: IndexNames) -> None:
    world = tool_world()
    telemetry = load(gateway, names, world.telemetry.events)
    store = OpenSearchAlertStore(gateway, names)
    store.write_alerts(LAB, world.alerts.alerts)
    coverage = OpenSearchCoverageInspector(gateway, names, timedelta(hours=1))
    registry = ToolRegistry(default_tools(telemetry, coverage, store, world.assets, 20, 2400))
    fake_registry = world.registry
    for name, arguments in (
        ("search_events", {"host": "web-1", "sources": ["system.auth"], "limit": 3}),
        ("search_events", {"host": "web-1", "sources": ["system.kernel"], "text": "oops"}),
        ("count_events", {"field": "host.name", "sources": ["system.auth"]}),
        ("logon_timeline", {"user": "mallory", "host": "db-1"}),
        ("related_alerts", {"all_hosts": True}),
        ("check_coverage", {}),
    ):
        real = registry.execute(ToolCall(name, arguments), world.context)
        fake = fake_registry.execute(ToolCall(name, arguments), world.context)
        assert real.status is not QueryStatus.ERROR, real.text
        assert (real.status, real.row_count, real.coverage_verified) == (
            fake.status,
            fake.row_count,
            fake.coverage_verified,
        ), name
