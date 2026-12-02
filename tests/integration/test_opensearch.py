"""Telemetry and alert round trips, and the four query outcomes, against a live OpenSearch."""

from __future__ import annotations

from datetime import timedelta

import pytest

from tests.builders import DB, T0, WEB, WINDOW, alert, event, scenario
from triagebench.adapters.opensearch.alerts import OpenSearchAlertStore
from triagebench.adapters.opensearch.coverage import OpenSearchCoverageInspector
from triagebench.adapters.opensearch.gateway import OpenSearchGateway
from triagebench.adapters.opensearch.mappings import IndexNames
from triagebench.adapters.opensearch.telemetry import (
    OpenSearchTelemetryQuery,
    OpenSearchTelemetryWriter,
)
from triagebench.domain.alert import SourceSystem
from triagebench.domain.errors import ExternalServiceError, NotFoundError
from triagebench.domain.query import FieldFilter, QueryStatus, TelemetryQuerySpec
from triagebench.domain.telemetry import EventDataset
from triagebench.domain.time import TimeWindow

pytestmark = pytest.mark.integration

HOUR = timedelta(hours=1)
LAB = scenario()


def every_hour(dataset: EventDataset, hours: int, host_name: str = "web-1") -> list[object]:
    host = WEB if host_name == "web-1" else DB
    return [
        event(
            f"{dataset.value}-{host.name}-{h}",
            at=T0 + h * HOUR + timedelta(minutes=5),
            dataset=dataset,
            host=host,
            line=h + 1,
        )
        for h in range(hours)
    ]


@pytest.fixture
def query(gateway: OpenSearchGateway, names: IndexNames) -> OpenSearchTelemetryQuery:
    writer = OpenSearchTelemetryWriter(gateway, names)
    writer.prepare(LAB)
    events = [
        *every_hour(EventDataset.AUTH, 48),  # complete for the whole 2-day window
        *every_hour(EventDataset.KERNEL, 10),  # data only in the first 10 hours
    ]
    stats = writer.write_events(LAB, events)  # type: ignore[arg-type]
    writer.finalize(LAB)
    assert (stats.written, stats.failed) == (58, 0)
    coverage = OpenSearchCoverageInspector(gateway, names, HOUR)
    return OpenSearchTelemetryQuery(gateway, names, coverage)


def spec(*sources: EventDataset, **kwargs: object) -> TelemetryQuerySpec:
    return TelemetryQuerySpec("lab", WINDOW, sources or (EventDataset.AUTH,), **kwargs)  # type: ignore[arg-type]


class TestQueryOutcomes:
    def test_hit_returns_events_in_time_order(self, query: OpenSearchTelemetryQuery) -> None:
        result = query.search(spec(limit=5))
        assert result.status is QueryStatus.HIT
        assert (len(result.rows), result.row_count, result.truncated) == (5, 48, True)
        assert [r.timestamp for r in result.rows] == sorted(r.timestamp for r in result.rows)
        assert result.rows[0].fields["source.ip"] == "10.9.9.9"

    def test_empty_with_full_coverage(self, query: OpenSearchTelemetryQuery) -> None:
        result = query.search(spec(filters=(FieldFilter("source.ip", "192.0.2.1"),)))
        assert result.status is QueryStatus.EMPTY_WITH_COVERAGE
        assert result.coverage is not None
        assert result.coverage.total_events == 48

    def test_empty_with_gaps_is_not_covered(self, query: OpenSearchTelemetryQuery) -> None:
        result = query.search(
            spec(EventDataset.KERNEL, filters=(FieldFilter("user.name", "nobody"),))
        )
        assert result.status is QueryStatus.EMPTY_NO_COVERAGE
        assert result.coverage is not None
        (entry,) = result.coverage.entries
        assert entry.gaps == (TimeWindow(T0 + 10 * HOUR, WINDOW.end),)

    def test_source_without_any_data(self, query: OpenSearchTelemetryQuery) -> None:
        result = query.search(spec(EventDataset.AUDITD))
        assert result.status is QueryStatus.EMPTY_NO_COVERAGE
        assert result.coverage is not None
        assert result.coverage.entries[0].gaps == (WINDOW,)

    def test_host_scope(self, query: OpenSearchTelemetryQuery) -> None:
        assert query.search(spec(host="db-1")).status is QueryStatus.EMPTY_NO_COVERAGE
        assert query.search(spec(host="web-1")).status is QueryStatus.HIT

    def test_unsupported_field(self, query: OpenSearchTelemetryQuery) -> None:
        result = query.search(spec(filters=(FieldFilter("labels.is_attack", "true"),)))
        assert result.status is QueryStatus.UNSUPPORTED

    def test_missing_index_is_an_error(self, gateway: OpenSearchGateway, names: IndexNames) -> None:
        coverage = OpenSearchCoverageInspector(gateway, names, HOUR)
        result = OpenSearchTelemetryQuery(gateway, names, coverage).search(spec())
        assert result.status is QueryStatus.ERROR
        assert coverage.inspect("lab", WINDOW, (EventDataset.AUTH,)).entries[0].event_count == 0


class TestWrites:
    def test_reingest_is_idempotent(self, gateway: OpenSearchGateway, names: IndexNames) -> None:
        writer = OpenSearchTelemetryWriter(gateway, names)
        writer.prepare(LAB)
        for _ in range(2):
            writer.write_events(LAB, [event("same-id")])
        writer.finalize(LAB)
        assert gateway.count(names.telemetry("lab"), {"query": {"match_all": {}}}) == 1

    def test_strict_mapping_rejects_unknown_fields(
        self, gateway: OpenSearchGateway, names: IndexNames
    ) -> None:
        OpenSearchTelemetryWriter(gateway, names).prepare(LAB)
        succeeded, failed = gateway.bulk_index(names.telemetry("lab"), [("x", {"is_attack": True})])
        assert (succeeded, failed) == (0, 1)

    def test_auto_create_is_disabled(self, gateway: OpenSearchGateway, names: IndexNames) -> None:
        with pytest.raises(ExternalServiceError):
            gateway.search(names.telemetry("never-created"), {"query": {"match_all": {}}})


class TestAlertStore:
    def test_round_trip_in_file_order(self, gateway: OpenSearchGateway, names: IndexNames) -> None:
        store = OpenSearchAlertStore(gateway, names)
        alerts = [
            alert("w-2", line=2),
            alert("w-1", line=1),
            alert("am-1", source=SourceSystem.AMINER, file="lab_aminer.json", line=1),
        ]
        assert store.write_alerts(LAB, alerts) == 3
        loaded = list(store.iter_alerts(LAB))
        assert [a.id for a in loaded] == ["am-1", "w-1", "w-2"]
        assert loaded[1].raw == alerts[1].raw

    def test_missing_index(self, gateway: OpenSearchGateway, names: IndexNames) -> None:
        with pytest.raises(NotFoundError):
            list(OpenSearchAlertStore(gateway, names).iter_alerts(LAB))
