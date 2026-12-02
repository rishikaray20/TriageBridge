"""OpenSearch implementations of `TelemetryWriter` and `TelemetryQuery`."""

from __future__ import annotations

from collections.abc import Iterable

from triagebench.adapters.opensearch.documents import document_to_event, event_to_document
from triagebench.adapters.opensearch.gateway import OpenSearchGateway
from triagebench.adapters.opensearch.mappings import Body, IndexNames, telemetry_template
from triagebench.domain.errors import ExternalServiceError
from triagebench.domain.query import QueryResult, TelemetryQuerySpec
from triagebench.domain.scenario import Scenario
from triagebench.domain.telemetry import ECS_FIELDS, TelemetryEvent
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
        unknown = [
            f.field
            for f in spec.filters
            if f.field not in ECS_FIELDS and f.field not in _QUERYABLE_CORE
        ]
        if unknown:
            return QueryResult.unsupported(spec, f"unsupported fields: {sorted(unknown)}")
        index = self._names.telemetry(spec.scenario_id)
        try:
            if not self._gateway.index_exists(index):
                return QueryResult.error(spec, f"no telemetry index for {spec.scenario_id}")
            response = self._gateway.search(index, _search_body(spec))
            total = int(response["hits"]["total"]["value"])
            if total == 0:
                coverage = self._coverage.inspect(
                    spec.scenario_id, spec.window, spec.sources, spec.host
                )
                return QueryResult.empty(spec, coverage)
            rows = tuple(document_to_event(hit["_source"]) for hit in response["hits"]["hits"])
            return QueryResult.hit(spec, rows, total)
        except ExternalServiceError as exc:
            return QueryResult.error(spec, str(exc))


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


def _search_body(spec: TelemetryQuerySpec) -> Body:
    filters = scope_filters(
        spec.window.start.isoformat(),
        spec.window.end.isoformat(),
        (source.value for source in spec.sources),
        spec.host,
    )
    filters.extend({"term": {item.field: item.value}} for item in spec.filters)
    return {
        "query": {"bool": {"filter": filters}},
        "size": spec.limit,
        "sort": [{"@timestamp": "asc"}, {"event.id": "asc"}],
        "track_total_hits": True,
    }
