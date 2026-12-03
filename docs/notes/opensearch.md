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

## Phase 2 query features (verified 2026-12-03)

Server `GET /` reports version 3.10.0. Documentation read on docs.opensearch.org ("latest",
i.e. 3.x) on 2026-12-03:

- **Message text search** (`TelemetryQuerySpec.text`). `message` is mapped as `text`
  (standard analyser) with a `raw` keyword sub-field (`adapters/opensearch/mappings.py`).
  We use `{"match": {"message": {"query": ..., "operator": "and"}}}`: the query text is
  analysed with the field's analyser and the tokens are combined with the operator; the
  default operator is `OR`, so `and` is set explicitly to require every word (any order).
  Source: <https://docs.opensearch.org/latest/query-dsl/full-text/match/>. The standard
  analyser does not stem (`rises` does not match `rise`). The same query on
  `rule.description` serves `AlertSearch.search_alerts(text=...)`.
- **`any_of`** (OR group, e.g. `source.ip` OR `destination.ip`). It is a nested
  `{"bool": {"should": [...], "minimum_should_match": 1}}` inside the outer `filter` list.
  The bool docs say that when a bool has `must` or `filter` clauses the default
  `minimum_should_match` is 0 (should clauses become optional), otherwise 1; we always set 1
  explicitly. Filter clauses do not score; results are sorted by time anyway.
  Source: <https://docs.opensearch.org/latest/query-dsl/compound/bool/>.
- **`count_by`** uses a `terms` aggregation (`field`, `size` = top N; default size 10) with
  `size: 0` hits and `track_total_hits: true`. Allowed field types: keyword, numeric, ip,
  boolean, date (so `message`, a text field, is UNSUPPORTED). Buckets have `key` and
  `doc_count`; `sum_other_doc_count` holds the rest. Counts can be approximate
  (`doc_count_error_upper_bound`). Source:
  <https://docs.opensearch.org/latest/aggregations/bucket/terms/>. Observed on
  `telemetry-russellmitchell`: numeric fields return numeric keys (`"key": 443`), ip fields
  string keys; we store both as text. Even with one shard, `doc_count_error_upper_bound` was
  non-zero for high-cardinality fields (the query ran with segment-level collection), so
  the top values are exact for frequent values but tail counts may be approximate; the
  tool reports the total from `hits.total` and the rest as "all other values".
- **Newest first**: `sort` on `@timestamp` and `event.id`, both `desc`.
- **AlertSearch**: `get_alert` is a `term` query on `alert.id` (the document id is also the
  alert id); `search_alerts` filters `@timestamp` range, `host.name`, optional text, sorted
  by `@timestamp` then `alert.id`, with `track_total_hits`.
- **Coverage edge buckets** (changed in Phase 2). Histogram buckets are epoch-aligned, but
  the tool windows start at the alert time minus 24 h, i.e. mid-bucket. Previously the
  histogram range was the window itself, so the first sliver (e.g. 03:57-04:00) was empty
  for most sources and reported as a gap: on the real index `system.auth` and `auditd.log`
  for `inet-firewall` were "incomplete" only because of a 3-minute sliver. Now the
  histogram range is the window widened to whole buckets, the event count comes from a
  `filter` aggregation on the exact window, and gaps (whole empty buckets) are clipped to
  the window. Integration tests (`tests/integration/test_opensearch_phase2.py`) cover this.

All of this is exercised against the live server by `tests/integration/test_opensearch_phase2.py`,
which runs the same contract suites (`tests/contracts/tools.py`) as the in-memory fakes.
