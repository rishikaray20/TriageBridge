"""Request bodies and result handling of the OpenSearch query adapters (no server)."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import timedelta
from typing import Any

import pytest

from tests.builders import T0, WINDOW, alert
from tests.fakes_tools import FakeCoverageInspector, world_events
from triagebench.adapters.opensearch.alerts import OpenSearchAlertStore, alert_search_body
from triagebench.adapters.opensearch.documents import alert_to_document
from triagebench.adapters.opensearch.gateway import OpenSearchGateway, Response
from triagebench.adapters.opensearch.mappings import Body, IndexNames
from triagebench.adapters.opensearch.telemetry import (
    OpenSearchTelemetryQuery,
    count_body,
    search_body,
    unsupported_fields,
)
from triagebench.domain.errors import ExternalServiceError, NotFoundError
from triagebench.domain.query import FieldFilter, QueryStatus, TelemetryQuerySpec
from triagebench.domain.telemetry import EventDataset
from triagebench.domain.time import TimeWindow

pytestmark = pytest.mark.unit


class StubGateway(OpenSearchGateway):
    """Answers `search` with canned responses and records request bodies."""

    def __init__(self, responses: list[Response], *, exists: bool = True) -> None:
        self.responses = responses
        self.exists = exists
        self.bodies: list[Body] = []
        self.error: Exception | None = None

    def index_exists(self, index: str) -> bool:  # noqa: ARG002
        return self.exists

    def search(self, index: str, body: Body) -> Response:  # noqa: ARG002
        if self.error is not None:
            raise self.error
        self.bodies.append(body)
        return self.responses.pop(0)


def hits(
    total: int, sources: list[Mapping[str, Any]] | None = None, aggs: Body | None = None
) -> Response:  # Any: JSON
    response: Body = {
        "hits": {"total": {"value": total}, "hits": [{"_source": s} for s in sources or []]}
    }
    if aggs is not None:
        response["aggregations"] = aggs
    return response


def spec(**kwargs: object) -> TelemetryQuerySpec:
    return TelemetryQuerySpec("lab", WINDOW, (EventDataset.AUTH,), **kwargs)  # type: ignore[arg-type]


def query(gateway: StubGateway) -> OpenSearchTelemetryQuery:
    return OpenSearchTelemetryQuery(gateway, IndexNames(), FakeCoverageInspector(world_events()))


class TestBodies:
    def test_text_any_of_and_order(self) -> None:
        group = (FieldFilter("source.ip", "10.0.0.1"), FieldFilter("destination.ip", "10.0.0.1"))
        body = search_body(
            spec(
                text="failed root",
                any_of=group,
                newest_first=True,
                host="web-1",
                filters=(FieldFilter("user.name", "root"),),
            )
        )
        filters = body["query"]["bool"]["filter"]
        assert {"term": {"host.name": "web-1"}} in filters
        assert {"term": {"user.name": "root"}} in filters
        assert {
            "bool": {
                "should": [
                    {"term": {"source.ip": "10.0.0.1"}},
                    {"term": {"destination.ip": "10.0.0.1"}},
                ],
                "minimum_should_match": 1,
            }
        } in filters
        assert {"match": {"message": {"query": "failed root", "operator": "and"}}} in filters
        assert body["sort"] == [{"@timestamp": "desc"}, {"event.id": "desc"}]
        assert body["track_total_hits"] is True

    def test_plain_search_has_no_optional_clauses(self) -> None:
        body = search_body(spec())
        assert len(body["query"]["bool"]["filter"]) == 2
        assert body["sort"][0] == {"@timestamp": "asc"}

    def test_count_body(self) -> None:
        body = count_body(spec(), "user.name", 7)
        assert body["size"] == 0
        assert body["aggs"] == {"by_field": {"terms": {"field": "user.name", "size": 7}}}

    def test_unsupported_fields(self) -> None:
        bad = spec(any_of=(FieldFilter("x.y", 1),), filters=(FieldFilter("host.name", "a"),))
        assert unsupported_fields(bad, extra=("message", "user.name")) == ["message", "x.y"]

    def test_alert_search_body(self) -> None:
        window = TimeWindow(T0, T0 + timedelta(hours=1))
        body = alert_search_body(window, "web-1", "nmap scan", 5)
        filters = body["query"]["bool"]["filter"]
        assert {"term": {"host.name": "web-1"}} in filters
        assert {"match": {"rule.description": {"query": "nmap scan", "operator": "and"}}} in filters
        assert body["size"] == 5
        assert body["track_total_hits"] is True
        assert {
            "range": {"@timestamp": {"gte": T0.isoformat(), "lt": window.end.isoformat()}}
        } in filters
        assert len(alert_search_body(window, None, None, 5)["query"]["bool"]["filter"]) == 1


class TestCountBy:
    def test_hit_buckets_keep_numeric_keys_as_text(self) -> None:
        aggs = {
            "by_field": {"buckets": [{"key": 22, "doc_count": 3}, {"key": "a", "doc_count": 1}]}
        }
        result = query(StubGateway([hits(4, aggs=aggs)])).count_by(spec(), "destination.port")
        assert result.status is QueryStatus.HIT
        assert [(b.value, b.count) for b in result.buckets] == [("22", 3), ("a", 1)]

    def test_zero_matches_use_coverage(self) -> None:
        result = query(StubGateway([hits(0)])).count_by(spec(host="web-1"), "user.name")
        assert result.status is QueryStatus.EMPTY_WITH_COVERAGE
        gappy = query(StubGateway([hits(0)])).count_by(
            TelemetryQuerySpec("lab", WINDOW, (EventDataset.KERNEL,)), "user.name"
        )
        assert gappy.status is QueryStatus.EMPTY_NO_COVERAGE

    def test_unsupported_and_text_fields(self) -> None:
        gateway = StubGateway([])
        assert query(gateway).count_by(spec(), "label").status is QueryStatus.UNSUPPORTED
        assert query(gateway).count_by(spec(), "message").status is QueryStatus.UNSUPPORTED
        assert gateway.bodies == []

    def test_missing_index_and_failures_are_errors(self) -> None:
        assert (
            query(StubGateway([], exists=False)).count_by(spec(), "user.name").status
            is QueryStatus.ERROR
        )
        failing = StubGateway([])
        failing.error = ExternalServiceError("boom")
        result = query(failing).count_by(spec(), "user.name")
        assert (result.status, result.detail) == (QueryStatus.ERROR, "boom")

    def test_search_rejects_unknown_any_of_fields(self) -> None:
        result = query(StubGateway([])).search(spec(any_of=(FieldFilter("secret", 1),)))
        assert result.status is QueryStatus.UNSUPPORTED


class TestAlertSearch:
    def test_get_and_search(self) -> None:
        document = alert_to_document(alert("a-1"))
        gateway = StubGateway([hits(1, [document]), hits(3, [document])])
        store = OpenSearchAlertStore(gateway, IndexNames("p-"))
        assert store.get_alert("lab", "a-1").id == "a-1"
        assert gateway.bodies[0]["query"] == {"term": {"alert.id": "a-1"}}
        found = store.search_alerts("lab", WINDOW, host="web-1", limit=1)
        assert (found.total, [a.id for a in found.alerts]) == (3, ["a-1"])

    def test_not_found(self) -> None:
        store = OpenSearchAlertStore(StubGateway([hits(0)]), IndexNames())
        with pytest.raises(NotFoundError):
            store.get_alert("lab", "nope")
        missing = OpenSearchAlertStore(StubGateway([], exists=False), IndexNames())
        with pytest.raises(NotFoundError):
            missing.search_alerts("lab", WINDOW)
