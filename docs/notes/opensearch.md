# OpenSearch: verified facts

Verified 2026-12-02.

- Image `opensearchproject/opensearch:3.10.0` and `opensearchproject/opensearch-dashboards:3.10.0`
  exist on Docker Hub (tags listed through the Docker Hub API); 3.10.0 was the newest release
  of both. Pulled and started locally.
- Security is disabled with `DISABLE_SECURITY_PLUGIN=true` and `DISABLE_INSTALL_DEMO_CONFIG=true`
  (dev only, bound to 127.0.0.1; ADR 0004). These variables are documented by the image.
- `action.auto_create_index=false` is set as an environment variable (the image turns dotted
  variables into settings). Confirmed through `GET _cluster/settings?include_defaults=true`
  and by an integration test: searching an index that was never created fails instead of
  creating it.
- Single node, 1 GB heap (`OPENSEARCH_HEAP`). Measured container memory with the
  russellmitchell telemetry indexed: about 1.7 GB.
- Client: `opensearch-py` 3.2.0. APIs used: `indices.put_index_template` (composable
  templates), `indices.create/exists/delete/refresh/get_mapping`, `search`, `count`,
  `cluster.health`, `helpers.bulk(..., raise_on_error=False, stats_only=True)` and
  `helpers.scan(..., preserve_order=True)`. Behaviour is covered by `tests/integration`.
- Coverage uses a `date_histogram` with `fixed_interval`, `min_doc_count: 0` and
  `extended_bounds`, so empty buckets are returned. Buckets are aligned to the epoch, not to
  the window start; gaps are clipped to the query window.
- Index templates: `triagebench-telemetry` for `telemetry-*`, `triagebench-alerts` for
  `alerts-*`, one shard, no replicas, `dynamic: strict`. Integration tests use a random
  `it-<hex>-` prefix for indices and templates and delete them afterwards.
