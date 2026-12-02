"""Thin, typed wrapper over the OpenSearch client: index lifecycle and bulk writes.

All OpenSearch exceptions are translated to `ExternalServiceError` here.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator, Mapping
from typing import Any, cast

from opensearchpy import OpenSearch, OpenSearchException
from opensearchpy import helpers as os_helpers

from triagebench.adapters.opensearch.mappings import Body
from triagebench.domain.errors import ExternalServiceError

# Any: search responses are heterogeneous JSON from the server.
type Response = Mapping[str, Any]


def build_client(url: str, timeout_seconds: int) -> OpenSearch:
    """Create a client for a single local node (dev-only, no TLS; ADR 0004)."""
    return OpenSearch(hosts=[url], timeout=timeout_seconds, http_compress=True)


class OpenSearchGateway:
    """Index templates, index creation, refresh, bulk index, search and scan."""

    def __init__(self, client: OpenSearch) -> None:
        """Wrap an OpenSearch client."""
        self._client = client

    def ensure_template(self, name: str, body: Body) -> None:
        """Create or replace an index template."""
        self._call(lambda: self._client.indices.put_index_template(name=name, body=body))

    def ensure_index(self, index: str) -> None:
        """Create `index` if it does not exist (mappings come from the template)."""
        if not self._call(lambda: self._client.indices.exists(index=index)):
            self._call(lambda: self._client.indices.create(index=index))

    def index_exists(self, index: str) -> bool:
        """True if `index` exists."""
        return bool(self._call(lambda: self._client.indices.exists(index=index)))

    def delete_index(self, index: str) -> None:
        """Delete `index` if it exists."""
        if self.index_exists(index):
            self._call(lambda: self._client.indices.delete(index=index))

    def refresh(self, index: str) -> None:
        """Make recent writes searchable."""
        self._call(lambda: self._client.indices.refresh(index=index))

    def get_mapping(self, index: str) -> Response:
        """Return the mapping of `index`."""
        return cast("Response", self._call(lambda: self._client.indices.get_mapping(index=index)))

    def bulk_index(self, index: str, documents: Iterable[tuple[str, Body]]) -> tuple[int, int]:
        """Index `(id, document)` pairs; return `(succeeded, failed)`."""
        actions = (
            {"_op_type": "index", "_index": index, "_id": doc_id, "_source": document}
            for doc_id, document in documents
        )
        succeeded, errors = self._call(
            lambda: os_helpers.bulk(self._client, actions, raise_on_error=False, stats_only=True)
        )
        return int(succeeded), int(errors)

    def search(self, index: str, body: Body) -> Response:
        """Run a search request."""
        return cast("Response", self._call(lambda: self._client.search(index=index, body=body)))

    def count(self, index: str, body: Body) -> int:
        """Count documents matching a query body."""
        response = self._call(lambda: self._client.count(index=index, body=body))
        return int(cast("Response", response)["count"])

    def scan(self, index: str, body: Body) -> Iterator[Response]:
        """Iterate over all hits of a query, in sort order."""
        try:
            hits = os_helpers.scan(self._client, query=body, index=index, preserve_order=True)
            for hit in hits:
                yield cast("Response", hit)
        except OpenSearchException as exc:
            msg = f"OpenSearch scan of {index} failed: {exc}"
            raise ExternalServiceError(msg) from exc

    def health(self) -> Response:
        """Return cluster health."""
        return cast("Response", self._call(self._client.cluster.health))

    @staticmethod
    def _call[T](operation: Callable[[], T]) -> T:
        try:
            return operation()
        except OpenSearchException as exc:
            msg = f"OpenSearch request failed: {exc}"
            raise ExternalServiceError(msg) from exc
