"""OpenSearch alert index: `AlertWriter` and `AlertSource` over `alerts-<scenario>`."""

from __future__ import annotations

from collections.abc import Iterable, Iterator

from triagebench.adapters.opensearch.documents import alert_to_document, document_to_alert
from triagebench.adapters.opensearch.gateway import OpenSearchGateway
from triagebench.adapters.opensearch.mappings import IndexNames, alerts_template
from triagebench.domain.alert import Alert
from triagebench.domain.errors import IntegrityError, NotFoundError
from triagebench.domain.scenario import Scenario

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
