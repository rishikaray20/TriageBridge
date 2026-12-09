"""Unit tests of the investigation tools against the fakes in `tests/fakes_tools.py`."""

from __future__ import annotations

from datetime import timedelta

import pytest

from tests.builders import T0
from tests.fakes_tools import ALERT_AT, HOUR, ToolWorld, tool_world
from triagebench.application.tools.common import Rendering, query_to_tool_result
from triagebench.application.tools.defaults import TOOL_NAMES
from triagebench.domain.errors import ExternalServiceError
from triagebench.domain.investigation import ToolResult
from triagebench.domain.llm import ToolCall
from triagebench.domain.query import QueryResult, QueryStatus, TelemetryQuerySpec
from triagebench.domain.telemetry import EventDataset

pytestmark = pytest.mark.unit


def call(world: ToolWorld, name: str, **arguments: object) -> ToolResult:
    return world.registry.execute(ToolCall(name, arguments), world.context)


@pytest.fixture
def world() -> ToolWorld:
    return tool_world()


class TestSearchEvents:
    def test_hit_renders_one_line_per_event(self, world: ToolWorld) -> None:
        result = call(world, "search_events", host="web-1", sources=["system.auth"], limit=3)
        assert (result.status, result.row_count, result.truncated) == (QueryStatus.HIT, 25, True)
        lines = result.text.splitlines()
        assert "25 matching events, showing 3; more exist" in lines[0]
        assert len(lines) == 4
        assert lines[1].startswith("2030-03-01T06:05:00Z system.auth web-1 event.action=ssh-login")
        assert "| Failed password for root" in lines[1]
        assert result.sources == (EventDataset.AUTH,)
        assert result.query_echo["limit"] == 3

    def test_rows_are_capped_at_max_rows(self) -> None:
        world = tool_world(max_rows=2)
        result = call(world, "search_events", host="web-1", limit=500)
        assert result.query_echo["limit"] == 2
        assert len(result.text.splitlines()) == 3

    def test_default_sources_are_narrowed_to_those_with_data(self, world: ToolWorld) -> None:
        result = call(world, "search_events", host="web-1", text="link up")
        assert result.status is QueryStatus.HIT
        assert "sources with data for this host" in result.text
        assert set(result.sources) == {
            EventDataset.AUTH,
            EventDataset.APACHE_ACCESS,
            EventDataset.KERNEL,
            EventDataset.SURICATA_EVE,
        }

    def test_ip_matches_source_or_destination(self, world: ToolWorld) -> None:
        result = call(world, "search_events", ip="10.0.0.10")
        assert result.row_count == 3
        assert world.telemetry.specs[-1].any_of[1].field == "destination.ip"

    def test_empty_with_complete_coverage_says_so(self, world: ToolWorld) -> None:
        result = call(world, "search_events", host="web-1", sources=["system.auth"], user="nobody")
        assert result.status is QueryStatus.EMPTY_WITH_COVERAGE
        assert "had complete coverage for host web-1" in result.text
        assert "absence is meaningful" in result.text
        assert result.coverage_verified == (EventDataset.AUTH,)
        assert result.host == "web-1"

    def test_empty_without_coverage_names_the_gaps(self, world: ToolWorld) -> None:
        result = call(world, "search_events", host="web-1", sources=["system.kernel"], text="oops")
        assert result.status is QueryStatus.EMPTY_NO_COVERAGE
        assert "BUT coverage is incomplete" in result.text
        assert "system.kernel: 4 events, 1 gap(s) totalling 21.0 h" in result.text
        assert "NOT evidence" in result.text
        assert result.coverage_verified == ()

    def test_unknown_host_has_no_data_anywhere(self, world: ToolWorld) -> None:
        result = call(world, "search_events", host="ghost")
        assert result.status is QueryStatus.EMPTY_NO_COVERAGE
        assert "system.auth: NO DATA" in result.text
        assert world.telemetry.specs == []

    def test_budget_cuts_rows_and_says_so(self) -> None:
        world = tool_world(max_rows=100, max_chars=600)
        result = call(world, "search_events", host="web-1")
        assert len(result.text) <= 600
        assert result.truncated
        assert "more rows not shown (output budget)" in result.text

    def test_backend_failure_is_an_error_result(self, world: ToolWorld) -> None:
        world.fail_all(ExternalServiceError("cluster red"))
        result = call(world, "search_events", host="web-1")
        assert result.status is QueryStatus.ERROR
        assert "ExternalServiceError: cluster red" in result.detail
        assert result.window == world.context.window


class TestClamping:
    def test_future_request_falls_back_to_the_horizon(self, world: ToolWorld) -> None:
        start = (ALERT_AT + 50 * HOUR).isoformat()
        end = (ALERT_AT + 60 * HOUR).isoformat()
        result = call(world, "search_events", host="web-1", start=start, end=end)
        assert result.window == world.context.window
        assert result.query_echo["start"] == "2030-03-01T06:00:00Z"
        assert result.query_echo["end"] == "2030-03-02T07:00:00Z"

    def test_partial_overlap_is_cut_and_naive_times_are_utc(self, world: ToolWorld) -> None:
        result = call(
            world,
            "search_events",
            host="web-1",
            sources=["system.auth"],
            start="2030-03-02T05:00:00",
            end="2030-03-03T00:00:00",
        )
        assert result.window is not None
        assert result.window.start == T0 + 29 * HOUR
        assert result.window.end == ALERT_AT + HOUR
        assert result.row_count == 2

    def test_nothing_after_the_look_ahead_is_visible(self, world: ToolWorld) -> None:
        result = call(
            world, "search_events", host="web-1", sources=["system.auth"], newest_first=True
        )
        assert "2030-03-02T06:05:00Z" in result.text.splitlines()[1]


class TestInvalidArguments:
    @pytest.mark.parametrize(
        ("tool", "arguments", "problem"),
        [
            ("search_events", {"colour": "red"}, "colour"),
            ("search_events", {"ip": "not-an-ip"}, "ip"),
            ("search_events", {"sources": ["windows.security"]}, "sources"),
            ("search_events", {"start": "yesterday"}, "start"),
            ("count_events", {"field": "message"}, "field"),
            ("entity_timeline", {"host": "web-1", "user": "root"}, "exactly one"),
            ("entity_timeline", {}, "exactly one"),
            ("logon_timeline", {}, "user, a host or both"),
            ("enrich_entity", {"entity": ""}, "entity"),
        ],
    )
    def test_become_error_results(
        self, world: ToolWorld, tool: str, arguments: dict[str, object], problem: str
    ) -> None:
        result = call(world, tool, **arguments)
        assert result.status is QueryStatus.ERROR
        assert result.text.startswith("invalid arguments")
        assert problem in result.text


@pytest.mark.parametrize("name", TOOL_NAMES)
def test_unparsed_model_arguments_are_rejected_by_every_tool(world: ToolWorld, name: str) -> None:
    assert world.tool(name).input_model.model_config.get("extra") == "forbid"
    result = call(world, name, __unparsed_arguments__="search web-1 please")
    assert result.status is QueryStatus.ERROR
    assert "__unparsed_arguments__" in result.text


class TestCountEvents:
    def test_counts_top_values(self, world: ToolWorld) -> None:
        result = call(world, "count_events", field="host.name", sources=["system.auth"], top=1)
        assert (result.status, result.row_count, result.truncated) == (QueryStatus.HIT, 50, True)
        assert "  db-1: 25" in result.text  # ties: lowest value first
        assert "(all other values: 25)" in result.text

    def test_zero_counts_state_coverage(self, world: ToolWorld) -> None:
        result = call(
            world,
            "count_events",
            field="user.name",
            host="web-1",
            sources=["system.auth"],
            user="x",
        )
        assert result.status is QueryStatus.EMPTY_WITH_COVERAGE
        assert result.coverage_verified == (EventDataset.AUTH,)
        assert "complete coverage" in result.text

    def test_unknown_host(self, world: ToolWorld) -> None:
        assert (
            call(world, "count_events", field="user.name", host="ghost").status
            is QueryStatus.EMPTY_NO_COVERAGE
        )

    def test_failure(self, world: ToolWorld) -> None:
        world.telemetry.fail = ExternalServiceError("down")
        result = call(world, "count_events", field="user.name", sources=["system.auth"])
        assert result.status is QueryStatus.ERROR


class TestTimelines:
    def test_host_timeline_is_chronological(self, world: ToolWorld) -> None:
        result = call(world, "entity_timeline", host="db-1")
        assert (result.status, result.row_count) == (QueryStatus.HIT, 25)
        assert "entity_timeline of host db-1" in result.text
        assert world.telemetry.specs[-1].sources == (EventDataset.AUTH,)

    def test_user_timeline_matches_user_or_target_user(self, world: ToolWorld) -> None:
        result = call(world, "entity_timeline", user="alice", limit=1)
        assert result.row_count == 25
        assert {f.field for f in world.telemetry.specs[-1].any_of} == {
            "user.name",
            "user.target.name",
        }

    def test_unknown_host_timeline(self, world: ToolWorld) -> None:
        assert call(world, "entity_timeline", host="ghost").status is QueryStatus.EMPTY_NO_COVERAGE

    def test_logon_timeline_only_shows_authentication(self, world: ToolWorld) -> None:
        result = call(world, "logon_timeline", user="root", host="web-1")
        assert (result.status, result.row_count) == (QueryStatus.HIT, 25)
        assert "logon_timeline of user root host web-1" in result.text
        assert result.sources == (EventDataset.AUTH,)
        assert "apache" not in result.text

    def test_logon_timeline_empty_with_coverage(self, world: ToolWorld) -> None:
        result = call(world, "logon_timeline", user="mallory", host="db-1")
        assert result.status is QueryStatus.EMPTY_WITH_COVERAGE
        assert "complete coverage for host db-1" in result.text

    def test_logon_timeline_without_logon_sources(self, world: ToolWorld) -> None:
        result = call(world, "logon_timeline", host="ghost")
        assert result.status is QueryStatus.EMPTY_NO_COVERAGE

    def test_process_tree_is_honestly_unsupported(self, world: ToolWorld) -> None:
        result = call(world, "process_tree", process="sshd")
        assert result.status is QueryStatus.UNSUPPORTED
        assert "no parent process id" in result.text
        assert result.host == "web-1"


class TestRelatedAlerts:
    def test_same_host_excludes_self_and_the_future(self, world: ToolWorld) -> None:
        result = call(world, "related_alerts")
        assert (result.status, result.row_count) == (QueryStatus.HIT, 1)
        assert "rule=5710" in result.text
        assert "a-self" not in result.text
        assert result.host == "web-1"

    def test_all_hosts_and_paging(self, world: ToolWorld) -> None:
        result = call(world, "related_alerts", all_hosts=True, limit=1)
        assert (result.row_count, result.truncated) == (2, True)
        assert result.host is None
        assert "2 other alerts, showing 1" in result.text

    def test_no_other_alerts_is_not_negative_evidence(self, world: ToolWorld) -> None:
        result = call(world, "related_alerts", text="kerberos")
        assert result.status is QueryStatus.EMPTY_NO_COVERAGE
        assert "not evidence that nothing happened" in result.text

    def test_other_host(self, world: ToolWorld) -> None:
        result = call(world, "related_alerts", host="db-1", text="authentication success")
        assert result.row_count == 1


class TestCheckCoverage:
    def test_reports_complete_and_gappy_sources(self, world: ToolWorld) -> None:
        result = call(world, "check_coverage")
        assert result.status is QueryStatus.HIT
        assert result.host == "web-1"
        assert result.window == world.context.window
        assert set(result.coverage_verified) == {EventDataset.AUTH, EventDataset.APACHE_ACCESS}
        assert result.sources == tuple(EventDataset)
        assert result.row_count == 25 + 25 + 4 + 3
        assert "system.kernel: 4 events, 1 gap(s)" in result.text
        assert "no data at all from: system.syslog" in result.text

    def test_requested_sources_only(self, world: ToolWorld) -> None:
        result = call(world, "check_coverage", host="db-1", sources=["system.auth", "system.auth"])
        assert (result.sources, result.coverage_verified) == (
            (EventDataset.AUTH,),
            (EventDataset.AUTH,),
        )

    def test_host_without_data(self, world: ToolWorld) -> None:
        result = call(world, "check_coverage", host="ghost")
        assert (result.status, result.row_count) == (QueryStatus.EMPTY_NO_COVERAGE, 0)
        assert result.coverage_verified == ()

    def test_window_is_clamped(self, world: ToolWorld) -> None:
        start = (ALERT_AT - timedelta(days=9)).isoformat()
        result = call(world, "check_coverage", start=start, end=ALERT_AT.isoformat())
        assert result.window is not None
        assert result.window.start == world.context.window.start
        assert result.window.end == ALERT_AT


class TestEnrichEntity:
    def test_documented_host(self, world: ToolWorld) -> None:
        result = call(world, "enrich_entity", entity="web-1")
        assert (result.status, result.row_count, result.host) == (QueryStatus.HIT, 1, "web-1")
        assert "role: company web server" in result.text
        assert "zone: dmz" in result.text

    def test_documented_ip(self, world: ToolWorld) -> None:
        result = call(world, "enrich_entity", entity="10.0.0.10")
        assert "IPv4 address 10.0.0.10 in a private (non-global) range" in result.text
        assert "documented asset web-1" in result.text
        assert (result.status, result.derived) == (QueryStatus.HIT, False)

    def test_undocumented_public_ip(self, world: ToolWorld) -> None:
        result = call(world, "enrich_entity", entity=" 8.8.8.8 ")
        assert (result.status, result.row_count, result.derived) == (QueryStatus.HIT, 1, True)
        assert "public (global) range" in result.text
        assert "undocumented" in result.text

    @pytest.mark.parametrize("ip", ["192.168.230.122", "172.19.130.4", "10.1.2.3", "fd00::1"])
    def test_undocumented_private_ip_is_a_derived_hit(self, world: ToolWorld, ip: str) -> None:
        # Regression (issue 3, E0b pilot): a private IP was empty_no_coverage although its
        # class is known offline. It is a HIT, marked derived, and never names a host.
        result = call(world, "enrich_entity", entity=ip)
        assert (result.status, result.derived, result.host) == (QueryStatus.HIT, True, None)
        assert "private (non-global) range" in result.text

    def test_undocumented_host_reveals_nothing(self, world: ToolWorld) -> None:
        result = call(world, "enrich_entity", entity="attacker_0")
        assert (result.status, result.derived) == (QueryStatus.EMPTY_NO_COVERAGE, False)
        assert "asset role: undocumented" in result.text
        assert "attack" not in result.text.replace("attacker_0", "")

    def test_special_addresses(self, world: ToolWorld) -> None:
        assert "loopback" in call(world, "enrich_entity", entity="127.0.0.1").text
        assert "IPv6" in call(world, "enrich_entity", entity="fe80::1").text


class TestQueryTranslation:
    def test_unsupported_query_result(self, world: ToolWorld) -> None:
        spec = TelemetryQuerySpec("lab", world.context.window, (EventDataset.AUTH,))
        result = query_to_tool_result(
            QueryResult.unsupported(spec, "unsupported fields: ['x']"),
            Rendering("search_events", "header", 500, {}),
        )
        assert result.status is QueryStatus.UNSUPPORTED
        assert result.text == "header: UNSUPPORTED: unsupported fields: ['x']"


def test_default_tools_are_complete_and_offered_in_order(world: ToolWorld) -> None:
    assert world.registry.names == TOOL_NAMES
    assert all(spec.parameters["type"] == "object" for spec in world.registry.specs())


def test_toolset_fingerprint_tracks_descriptions_and_schemas(world: ToolWorld) -> None:
    registry = world.registry
    same = registry.subset([spec.name for spec in registry.specs()])
    assert same.fingerprint() == registry.fingerprint()
    fewer = registry.subset([registry.specs()[0].name])
    assert fewer.fingerprint() != registry.fingerprint()
