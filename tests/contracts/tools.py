"""Behaviour every telemetry query, alert search and investigation tool must show.

`TelemetryQueryContract` and `AlertSearchContract` run against the fakes (unit) and the
OpenSearch adapters (integration). `InvestigationToolContract` runs against every tool.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from datetime import timedelta

import pytest
from pydantic import BaseModel

from tests.builders import DB, T0, WEB, WINDOW, alert
from tests.fakes_tools import HOUR, world_events
from triagebench.domain.alert import Alert
from triagebench.domain.errors import ExternalServiceError, NotFoundError
from triagebench.domain.investigation import InvestigationContext
from triagebench.domain.query import FieldFilter, QueryStatus, TelemetryQuerySpec
from triagebench.domain.telemetry import EventDataset, TelemetryEvent
from triagebench.domain.time import TimeWindow
from triagebench.ports.alerts import AlertSearch
from triagebench.ports.telemetry import TelemetryQuery
from triagebench.ports.tools import InvestigationTool

type MakeQuery = Callable[[Sequence[TelemetryEvent]], TelemetryQuery]
type MakeAlertSearch = Callable[[Sequence[Alert]], AlertSearch]


def _spec(*sources: EventDataset, **kwargs: object) -> TelemetryQuerySpec:
    return TelemetryQuerySpec("lab", WINDOW, sources or (EventDataset.AUTH,), **kwargs)  # type: ignore[arg-type]


class TelemetryQueryContract:
    """Subclass and provide `make_query` (events -> a `TelemetryQuery` serving them)."""

    @pytest.fixture
    def query(self, make_query: MakeQuery) -> TelemetryQuery:
        return make_query(world_events())

    def test_text_needs_every_word(self, query: TelemetryQuery) -> None:
        result = query.search(_spec(text="session opened alice", host="db-1"))
        assert (result.status, result.row_count) == (QueryStatus.HIT, 48)
        assert all("alice" in row.message for row in result.rows)
        none = query.search(_spec(text="session opened mallory", host="db-1"))
        assert none.status is QueryStatus.EMPTY_WITH_COVERAGE

    def test_any_of_is_an_or_group(self, query: TelemetryQuery) -> None:
        group = (FieldFilter("source.ip", "10.0.0.10"), FieldFilter("destination.ip", "10.0.0.10"))
        result = query.search(_spec(*tuple(EventDataset), any_of=group))
        assert (result.status, result.row_count) == (QueryStatus.HIT, 3)
        assert {row.dataset for row in result.rows} == {EventDataset.SURICATA_EVE}

    def test_any_of_combines_with_filters(self, query: TelemetryQuery) -> None:
        group = (FieldFilter("user.name", "alice"), FieldFilter("user.name", "root"))
        both = query.search(_spec(any_of=group))
        assert both.row_count == 96
        only_web = query.search(_spec(any_of=group, host="web-1"))
        assert only_web.row_count == 48

    def test_newest_first_and_limit(self, query: TelemetryQuery) -> None:
        result = query.search(_spec(host="web-1", limit=3, newest_first=True))
        stamps = [row.timestamp for row in result.rows]
        assert stamps == sorted(stamps, reverse=True)
        assert (len(result.rows), result.row_count, result.truncated) == (3, 48, True)
        assert stamps[0] == T0 + 47 * HOUR + timedelta(minutes=5)

    def test_empty_states_coverage(self, query: TelemetryQuery) -> None:
        gappy = query.search(_spec(EventDataset.KERNEL, text="nothing-like-this"))
        assert gappy.status is QueryStatus.EMPTY_NO_COVERAGE
        assert gappy.coverage is not None
        assert gappy.coverage.entries[0].event_count == 10

    def test_edge_buckets_are_judged_over_their_whole_period(self, query: TelemetryQuery) -> None:
        # web-1 logs auth at :05 every hour; the window starts and ends mid-bucket, where
        # its edge slivers hold no events. They are not gaps.
        window = TimeWindow(
            T0 + 6 * HOUR + timedelta(minutes=30), T0 + 9 * HOUR + timedelta(minutes=3)
        )
        unmatched = (FieldFilter("user.name", "nobody"),)
        spec = TelemetryQuerySpec("lab", window, (EventDataset.AUTH,), unmatched, host="web-1")
        result = query.search(spec)
        assert result.status is QueryStatus.EMPTY_WITH_COVERAGE
        assert result.coverage is not None
        assert result.coverage.entries[0].event_count == 2

    def test_unknown_field_is_unsupported(self, query: TelemetryQuery) -> None:
        result = query.search(_spec(any_of=(FieldFilter("label.is_attack", "x"),)))
        assert result.status is QueryStatus.UNSUPPORTED
        counted = query.count_by(_spec(), "label.is_attack")
        assert counted.status is QueryStatus.UNSUPPORTED

    def test_count_by_counts_top_values(self, query: TelemetryQuery) -> None:
        result = query.count_by(_spec(EventDataset.AUTH, EventDataset.KERNEL), "host.name", top=5)
        assert result.status is QueryStatus.HIT
        assert result.total == 106
        assert [(b.value, b.count) for b in result.buckets] == [("web-1", 58), ("db-1", 48)]
        ports = query.count_by(_spec(EventDataset.SURICATA_EVE), "destination.port")
        assert [(b.value, b.count) for b in ports.buckets] == [("22", 3)]

    def test_count_by_respects_top_and_filters(self, query: TelemetryQuery) -> None:
        result = query.count_by(_spec(EventDataset.AUTH), "user.name", top=1)
        assert (result.total, len(result.buckets)) == (96, 1)
        ip = (FieldFilter("source.ip", "10.9.9.9"), FieldFilter("destination.ip", "10.9.9.9"))
        flows = query.count_by(_spec(EventDataset.SURICATA_EVE, any_of=ip), "event.action")
        assert [(b.value, b.count) for b in flows.buckets] == [("flow", 3)]

    def test_count_by_empty_states_coverage(self, query: TelemetryQuery) -> None:
        full = query.count_by(_spec(filters=(FieldFilter("user.name", "nobody"),)), "host.name")
        assert full.status is QueryStatus.EMPTY_WITH_COVERAGE
        gappy = query.count_by(_spec(EventDataset.KERNEL, text="absent"), "host.name")
        assert gappy.status is QueryStatus.EMPTY_NO_COVERAGE


class AlertSearchContract:
    """Subclass and provide `make_alert_search` (alerts -> an `AlertSearch` serving them)."""

    @pytest.fixture
    def search(self, make_alert_search: MakeAlertSearch) -> AlertSearch:
        return make_alert_search(
            [
                alert("a-1", at=T0 + HOUR, line=1),
                alert("a-2", at=T0 + 2 * HOUR, line=2, host=DB),
                alert("a-3", at=T0 + 3 * HOUR, line=3, description="Suricata: ET SCAN nmap"),
                alert("a-4", at=T0 + 30 * HOUR, line=4),
            ]
        )

    def test_get_alert(self, search: AlertSearch) -> None:
        found = search.get_alert("lab", "a-2")
        assert (found.id, found.host.name) == ("a-2", "db-1")
        with pytest.raises(NotFoundError):
            search.get_alert("lab", "missing")

    def test_window_host_and_order(self, search: AlertSearch) -> None:
        window = TimeWindow(T0, T0 + 10 * HOUR)
        everything = search.search_alerts("lab", window)
        assert [a.id for a in everything.alerts] == ["a-1", "a-2", "a-3"]
        on_web = search.search_alerts("lab", window, host=WEB.name)
        assert ([a.id for a in on_web.alerts], on_web.total) == (["a-1", "a-3"], 2)

    def test_window_is_half_open_and_host_is_matched_by_name(self, search: AlertSearch) -> None:
        # a-1 at T0+1h, a-2 at T0+2h (db-1), a-3 at T0+3h: [T0+1h, T0+3h) holds a-1 and a-2.
        window = TimeWindow(T0 + HOUR, T0 + 3 * HOUR)
        assert [a.id for a in search.search_alerts("lab", window).alerts] == ["a-1", "a-2"]
        on_db = search.search_alerts("lab", window, host=DB.name)
        assert ([a.id for a in on_db.alerts], on_db.total) == (["a-2"], 1)
        assert search.search_alerts("lab", window, host="10.0.0.20").total == 0

    def test_limit_one_still_reports_the_exact_total(self, search: AlertSearch) -> None:
        page = search.search_alerts("lab", TimeWindow(T0, T0 + 40 * HOUR), host=WEB.name, limit=1)
        assert ([a.id for a in page.alerts], page.total) == (["a-1"], 3)

    def test_text_and_limit(self, search: AlertSearch) -> None:
        window = TimeWindow(T0, T0 + 40 * HOUR)
        scans = search.search_alerts("lab", window, text="nmap scan")
        assert [a.id for a in scans.alerts] == ["a-3"]
        page = search.search_alerts("lab", window, limit=2)
        assert (len(page.alerts), page.total) == (2, 4)


class InvestigationToolContract:
    """Subclass and provide `tool`, `failing_tool`, `tiny_tool` and `arguments` fixtures.

    `failing_tool` has backends that raise; `tiny_tool` has a 250-character budget and
    `max_rows` 1000 over the same synthetic data.
    """

    TINY_BUDGET = 250

    def test_identity_and_schema(self, tool: InvestigationTool) -> None:
        assert tool.name.strip()
        assert tool.description.strip()
        schema = tool.input_model.model_json_schema()
        assert schema["type"] == "object"
        assert "start" in schema["properties"]
        assert "end" in schema["properties"]

    def test_runs(
        self,
        tool: InvestigationTool,
        arguments: Mapping[str, object],
        context: InvestigationContext,
    ) -> None:
        result = tool.run(self._validate(tool, arguments), context)
        assert result.tool == tool.name
        assert result.text.strip()

    def test_never_raises_on_backend_failure(
        self,
        failing_tool: InvestigationTool,
        arguments: Mapping[str, object],
        context: InvestigationContext,
    ) -> None:
        result = failing_tool.run(self._validate(failing_tool, arguments), context)
        assert result.status in {QueryStatus.ERROR, QueryStatus.UNSUPPORTED}
        if result.status is QueryStatus.ERROR:
            assert "backend down" in result.detail

    @pytest.mark.parametrize(
        ("start_hours", "end_hours"), [(-500, 500), (100, 200), (-200, -100), (5, 1)]
    )
    def test_respects_the_horizon(
        self,
        tool: InvestigationTool,
        arguments: Mapping[str, object],
        context: InvestigationContext,
        start_hours: int,
        end_hours: int,
    ) -> None:
        moment = context.alert.timestamp
        bounds = {
            "start": (moment + timedelta(hours=start_hours)).isoformat(),
            "end": (moment + timedelta(hours=end_hours)).isoformat(),
        }
        result = tool.run(self._validate(tool, {**arguments, **bounds}), context)
        allowed = context.window
        assert result.window is not None
        assert allowed.start <= result.window.start < result.window.end <= allowed.end
        assert str(result.query_echo["start"]) >= allowed.start.isoformat().replace("+00:00", "Z")

    def test_rendering_within_budget(
        self,
        tiny_tool: InvestigationTool,
        arguments: Mapping[str, object],
        context: InvestigationContext,
    ) -> None:
        result = tiny_tool.run(self._validate(tiny_tool, arguments), context)
        assert len(result.text) <= self.TINY_BUDGET

    def test_wrong_argument_type_is_an_error(
        self, tool: InvestigationTool, context: InvestigationContext
    ) -> None:
        class Other(BaseModel):
            pass

        assert tool.run(Other(), context).status is QueryStatus.ERROR

    @staticmethod
    def _validate(tool: InvestigationTool, arguments: Mapping[str, object]) -> BaseModel:
        return tool.input_model.model_validate(dict(arguments))


BACKEND_DOWN = ExternalServiceError("backend down")
