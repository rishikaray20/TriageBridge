"""OpenSearch alert index: `AlertWriter`, `AlertSource` and `AlertSearch` over `alerts-<scenario>`.

The alert index holds detector output only, never labels (ADR 0009).
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator

from triagebench.adapters.opensearch.documents import alert_to_document, document_to_alert
from triagebench.adapters.opensearch.gateway import OpenSearchGateway
from triagebench.adapters.opensearch.mappings import Body, IndexNames, alerts_template
from triagebench.domain.alert import Alert
from triagebench.domain.errors import IntegrityError, NotFoundError
from triagebench.domain.scenario import Scenario
from triagebench.domain.time import TimeWindow
from triagebench.ports.alerts import AlertSearchResult

ALERTS_TEMPLATE_NAME = "triagebench-alerts"
_BATCH = 2000


class OpenSearchAlertStore:
    """Writes alerts idempotently (doc id = alert id) and reads them back in file order."""

    def __init__(self, gateway: OpenSearchGateway, names: IndexNames) -> None:
        """Wire the gateway and index naming."""
        self._gateway = gateway
        self._names = names

    def write_alerts(self, scenario: Scenario, alerts: Iterable[Alert]) -> int:
        """Index alerts; raise if any document is rejected."""
        index = self._names.alerts(scenario.name)
        template_name = f"{self._names.prefix}{ALERTS_TEMPLATE_NAME}"
        self._gateway.ensure_template(template_name, alerts_template(self._names.alerts_pattern))
        self._gateway.ensure_index(index)
        written = 0
        batch: list[Alert] = []
        for alert in alerts:
            batch.append(alert)
            if len(batch) >= _BATCH:
                written += self._flush(index, batch)
        written += self._flush(index, batch)
        self._gateway.refresh(index)
        return written

    def iter_alerts(self, scenario: Scenario) -> Iterator[Alert]:
        """Yield the scenario's alerts ordered by source file and line."""
        index = self._names.alerts(scenario.name)
        if not self._gateway.index_exists(index):
            msg = f"no alert index for {scenario.name}; run `tb data ingest` first"
            raise NotFoundError(msg)
        body = {
            "query": {"match_all": {}},
            "sort": [{"log.file.path": "asc"}, {"event.sequence": "asc"}],
        }
        for hit in self._gateway.scan(index, body):
            yield document_to_alert(hit["_source"])

    def get_alert(self, scenario_id: str, alert_id: str) -> Alert:
        """Return one alert by id.

        Raises:
            NotFoundError: If the index or the alert does not exist.
        """
        index = self._existing_index(scenario_id)
        body = {"query": {"term": {"alert.id": alert_id}}, "size": 1}
        hits = self._gateway.search(index, body)["hits"]["hits"]
        if not hits:
            msg = f"alert {alert_id!r} not found in {index}"
            raise NotFoundError(msg)
        return document_to_alert(hits[0]["_source"])

    def search_alerts(
        self,
        scenario_id: str,
        window: TimeWindow,
        host: str | None = None,
        text: str | None = None,
        limit: int = 20,
    ) -> AlertSearchResult:
        """Alerts in `window` (time order), optionally on `host` or matching `text`.

        `text` is a `match` on `rule.description` with `operator: and`.

        Raises:
            NotFoundError: If the scenario has no alert index.
        """
        index = self._existing_index(scenario_id)
        response = self._gateway.search(index, alert_search_body(window, host, text, limit))
        alerts = tuple(document_to_alert(hit["_source"]) for hit in response["hits"]["hits"])
        return AlertSearchResult(alerts=alerts, total=int(response["hits"]["total"]["value"]))

    def _existing_index(self, scenario_id: str) -> str:
        index = self._names.alerts(scenario_id)
        if not self._gateway.index_exists(index):
            msg = f"no alert index for {scenario_id}"
            raise NotFoundError(msg)
        return index

    def _flush(self, index: str, batch: list[Alert]) -> int:
        if not batch:
            return 0
        written, failed = self._gateway.bulk_index(
            index, ((alert.id, alert_to_document(alert)) for alert in batch)
        )
        batch.clear()
        if failed:
            msg = f"{failed} alerts were rejected by {index}"
            raise IntegrityError(msg)
        return written


def alert_search_body(window: TimeWindow, host: str | None, text: str | None, limit: int) -> Body:
    """Request body for `search_alerts` (filter context, sorted by time then id)."""
    filters: list[Body] = [
        {"range": {"@timestamp": {"gte": window.start.isoformat(), "lt": window.end.isoformat()}}}
    ]
    if host is not None:
        filters.append({"term": {"host.name": host}})
    if text is not None:
        filters.append({"match": {"rule.description": {"query": text, "operator": "and"}}})
    return {
        "query": {"bool": {"filter": filters}},
        "size": limit,
        "sort": [{"@timestamp": "asc"}, {"alert.id": "asc"}],
        "track_total_hits": True,
    }
