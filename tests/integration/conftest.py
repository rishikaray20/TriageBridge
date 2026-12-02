"""Integration fixtures: a live OpenSearch from `docker compose` (or the CI service container).

Tests are skipped when OpenSearch is unreachable, unless `TB_REQUIRE_INTEGRATION=1` (CI and
`scripts/gates.sh integration`), in which case they fail. Every test run uses its own index
prefix and deletes its indices afterwards, so the lab's real indices are never touched.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator

import pytest
from opensearchpy import OpenSearch

from triagebench.adapters.opensearch.gateway import OpenSearchGateway, build_client
from triagebench.adapters.opensearch.mappings import IndexNames
from triagebench.domain.errors import ExternalServiceError

URL = os.environ.get("TB_OPENSEARCH__URL", "http://localhost:9200")


@pytest.fixture(scope="session")
def client() -> Iterator[OpenSearch]:
    os_client = build_client(URL, timeout_seconds=30)
    try:
        OpenSearchGateway(os_client).health()
    except ExternalServiceError as exc:
        if os.environ.get("TB_REQUIRE_INTEGRATION") == "1":
            pytest.fail(f"OpenSearch at {URL} is required but unreachable: {exc}")
        pytest.skip(f"OpenSearch at {URL} unreachable")
    yield os_client
    os_client.close()


@pytest.fixture(scope="session")
def gateway(client: OpenSearch) -> OpenSearchGateway:
    return OpenSearchGateway(client)


@pytest.fixture
def names(client: OpenSearch) -> Iterator[IndexNames]:
    prefix = f"it-{uuid.uuid4().hex[:8]}-"
    yield IndexNames(prefix)
    client.indices.delete(index=f"{prefix}*", ignore_unavailable=True)
    for template in ("triagebench-telemetry", "triagebench-alerts"):
        client.indices.delete_index_template(name=f"{prefix}{template}", ignore=[404])
