"""OpenSearch implementations of `TelemetryWriter` and `TelemetryQuery`."""

from __future__ import annotations

from collections.abc import Iterable

from triagebench.adapters.opensearch.documents import document_to_event, event_to_document
from triagebench.adapters.opensearch.gateway import OpenSearchGateway, Response
from triagebench.adapters.opensearch.mappings import Body, IndexNames, telemetry_template
from triagebench.domain.coverage import CoverageReport
from triagebench.domain.errors import ExternalServiceError
from triagebench.domain.query import (
    CountResult,
    FieldCount,
    QueryResult,
    QueryStatus,
    TelemetryQuerySpec,
)
from triagebench.domain.scenario import Scenario
from triagebench.domain.telemetry import ECS_FIELDS, FieldType, TelemetryEvent
from triagebench.ports.telemetry import CoverageInspector, WriteStats

TELEMETRY_TEMPLATE_NAME = "triagebench-telemetry"
# Core fields agents may filter on in addition to the ECS allowlist.
_QUERYABLE_CORE = frozenset({"host.name", "host.ip", "event.dataset", "log.file.path"})


class OpenSearchTelemetryWriter:
    """Bulk-indexes telemetry into `telemetry-<scenario>` with deterministic ids."""

    def __init__(self, gateway: OpenSearchGateway, names: IndexNames) -> None:
        """Wire the gateway and index naming."""
        self._gateway = gateway
        self._names = names

    def prepare(self, scenario: Scenario) -> None:
        """Install the template and create the scenario's index."""
        template_name = f"{self._names.prefix}{TELEMETRY_TEMPLATE_NAME}"
        self._gateway.ensure_template(
            template_name, telemetry_template(self._names.telemetry_pattern)
        )
        self._gateway.ensure_index(self._names.telemetry(scenario.name))

    def write_events(self, scenario: Scenario, events: Iterable[TelemetryEvent]) -> WriteStats:
        """Index events; re-running with the same events overwrites, never duplicates."""
        documents = ((event.event_id, event_to_document(event)) for event in events)
        written, failed = self._gateway.bulk_index(self._names.telemetry(scenario.name), documents)
        return WriteStats(written=written, failed=failed)

    def finalize(self, scenario: Scenario) -> None:
        """Refresh the index so that new events are searchable."""
        self._gateway.refresh(self._names.telemetry(scenario.name))


class OpenSearchTelemetryQuery:
    """Coverage-aware telemetry search: an empty result always carries a coverage report."""

    def __init__(
        self, gateway: OpenSearchGateway, names: IndexNames, coverage: CoverageInspector
    ) -> None:
        """Wire the gateway, index naming and the coverage inspector."""
        self._gateway = gateway
        self._names = names
        self._coverage = coverage

    def search(self, spec: TelemetryQuerySpec) -> QueryResult:
        """Run `spec` and classify the outcome (HIT, EMPTY_*, UNSUPPORTED, ERROR)."""
        unknown = unsupported_fields(spec)
        if unknown:
            return QueryResult.unsupported(spec, f"unsupported fields: {unknown}")
        index = self._names.telemetry(spec.scenario_id)
        try:
            if not self._gateway.index_exists(index):
                return QueryResult.error(spec, f"no telemetry index for {spec.scenario_id}")
            response = self._gateway.search(index, search_body(spec))
            total = int(response["hits"]["total"]["value"])
            if total == 0:
                return QueryResult.empty(spec, self._inspect(spec))
            rows = tuple(document_to_event(hit["_source"]) for hit in response["hits"]["hits"])
            return QueryResult.hit(spec, rows, total)
        except ExternalServiceError as exc:
            return QueryResult.error(spec, str(exc))

    def count_by(self, spec: TelemetryQuerySpec, field: str, top: int = 10) -> CountResult:
        """Count events matching `spec` by the `top` most frequent values of `field`.

        Uses a `terms` aggregation; zero matches follow the coverage rule of `search`.
        """
        unknown = unsupported_fields(spec, extra=(field,))
        if unknown or ECS_FIELDS.get(field) is FieldType.TEXT:
            reason = f"unsupported fields: {unknown or [field]}"
            return CountResult(QueryStatus.UNSUPPORTED, spec, field, detail=reason)
        index = self._names.telemetry(spec.scenario_id)
        try:
            if not self._gateway.index_exists(index):
                detail = f"no telemetry index for {spec.scenario_id}"
                return CountResult(QueryStatus.ERROR, spec, field, detail=detail)
            response = self._gateway.search(index, count_body(spec, field, top))
            return self._count_result(spec, field, response)
        except ExternalServiceError as exc:
            return CountResult(QueryStatus.ERROR, spec, field, detail=str(exc))

    def _count_result(
        self, spec: TelemetryQuerySpec, field: str, response: Response
    ) -> CountResult:
        total = int(response["hits"]["total"]["value"])
        if total == 0:
            coverage = self._inspect(spec)
            status = (
                QueryStatus.EMPTY_WITH_COVERAGE
                if coverage.is_complete
                else QueryStatus.EMPTY_NO_COVERAGE
            )
            return CountResult(status, spec, field, coverage=coverage)
        buckets = tuple(
            FieldCount(str(bucket["key"]), int(bucket["doc_count"]))
            for bucket in response["aggregations"]["by_field"]["buckets"]
        )
        return CountResult(QueryStatus.HIT, spec, field, buckets=buckets, total=total)

    def _inspect(self, spec: TelemetryQuerySpec) -> CoverageReport:
        return self._coverage.inspect(spec.scenario_id, spec.window, spec.sources, spec.host)


def unsupported_fields(spec: TelemetryQuerySpec, extra: Iterable[str] = ()) -> list[str]:
    """Fields named by `spec` (and `extra`) that agents may not query, sorted."""
    named = [item.field for item in (*spec.filters, *spec.any_of)]
    named.extend(extra)
    return sorted(
        {name for name in named if name not in ECS_FIELDS and name not in _QUERYABLE_CORE}
    )


def scope_filters(
    scenario_window_start: str, scenario_window_end: str, sources: Iterable[str], host: str | None
) -> list[Body]:
    """Filters shared by search and coverage: window, sources and optional host."""
    filters: list[Body] = [
        {"range": {"@timestamp": {"gte": scenario_window_start, "lt": scenario_window_end}}},
        {"terms": {"event.dataset": sorted(sources)}},
    ]
    if host is not None:
        filters.append({"term": {"host.name": host}})
    return filters


def query_filters(spec: TelemetryQuerySpec) -> list[Body]:
    """All filter clauses of `spec`: scope, exact filters, the `any_of` group and the text.

    Everything runs in filter context (no scoring): rows are sorted by time, not relevance.
    `any_of` becomes a nested `bool.should` with `minimum_should_match: 1`, because a `should`
    next to `filter` clauses is optional by default. `text` is a `match` on the analysed
    `message` field with `operator: and` (every term must occur, in any order).
    """
    filters = scope_filters(
        spec.window.start.isoformat(),
        spec.window.end.isoformat(),
        (source.value for source in spec.sources),
        spec.host,
    )
    filters.extend({"term": {item.field: item.value}} for item in spec.filters)
    if spec.any_of:
        should = [{"term": {item.field: item.value}} for item in spec.any_of]
        filters.append({"bool": {"should": should, "minimum_should_match": 1}})
    if spec.text is not None:
        filters.append({"match": {"message": {"query": spec.text, "operator": "and"}}})
    return filters


def search_body(spec: TelemetryQuerySpec) -> Body:
    """Request body for `TelemetryQuery.search`."""
    order = "desc" if spec.newest_first else "asc"
    return {
        "query": {"bool": {"filter": query_filters(spec)}},
        "size": spec.limit,
        "sort": [{"@timestamp": order}, {"event.id": order}],
        "track_total_hits": True,
    }


def count_body(spec: TelemetryQuerySpec, field: str, top: int) -> Body:
    """Request body for `TelemetryQuery.count_by`: a `terms` aggregation on `field`."""
    return {
        "query": {"bool": {"filter": query_filters(spec)}},
        "size": 0,
        "track_total_hits": True,
        "aggs": {"by_field": {"terms": {"field": field, "size": top}}},
    }
