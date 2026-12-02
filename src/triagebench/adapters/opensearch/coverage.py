"""OpenSearch implementation of `CoverageInspector`.

For each source, counts events in the window and finds empty fixed-size buckets with a
`date_histogram` (`min_doc_count: 0`, bounded to the window). Consecutive empty buckets are
merged into one gap. Bucket size is configurable (`coverage.bucket_minutes`).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from triagebench.adapters.opensearch.gateway import OpenSearchGateway
from triagebench.adapters.opensearch.mappings import Body, IndexNames
from triagebench.adapters.opensearch.telemetry import scope_filters
from triagebench.domain.coverage import CoverageReport, SourceCoverage
from triagebench.domain.telemetry import EventDataset
from triagebench.domain.time import TimeWindow


class OpenSearchCoverageInspector:
    """Reports event counts and gaps per source for a host and window."""

    def __init__(self, gateway: OpenSearchGateway, names: IndexNames, bucket: timedelta) -> None:
        """Wire the gateway, index naming and the gap granularity."""
        self._gateway = gateway
        self._names = names
        self._bucket = bucket

    def inspect(
        self,
        scenario_id: str,
        window: TimeWindow,
        sources: tuple[EventDataset, ...],
        host: str | None = None,
    ) -> CoverageReport:
        """Return one `SourceCoverage` per requested source."""
        index = self._names.telemetry(scenario_id)
        exists = self._gateway.index_exists(index)
        entries = tuple(
            self._source_coverage(index, window, source, host)
            if exists
            else SourceCoverage(source=source, window=window, event_count=0, host=host)
            for source in sources
        )
        return CoverageReport(window=window, entries=entries, bucket=self._bucket)

    def _source_coverage(
        self, index: str, window: TimeWindow, source: EventDataset, host: str | None
    ) -> SourceCoverage:
        response = self._gateway.search(index, self._body(window, source, host))
        count = int(response["hits"]["total"]["value"])
        buckets = response["aggregations"]["per_bucket"]["buckets"]
        empty = [
            datetime.fromtimestamp(int(bucket["key"]) / 1000, tz=UTC)
            for bucket in buckets
            if int(bucket["doc_count"]) == 0
        ]
        gaps = _merge_gaps(empty, self._bucket, window) if count else ()
        return SourceCoverage(source=source, window=window, event_count=count, gaps=gaps, host=host)

    def _body(self, window: TimeWindow, source: EventDataset, host: str | None) -> Body:
        start, end = window.start.isoformat(), window.end.isoformat()
        last = window.end - timedelta(milliseconds=1)
        return {
            "size": 0,
            "track_total_hits": True,
            "query": {"bool": {"filter": scope_filters(start, end, [source.value], host)}},
            "aggs": {
                "per_bucket": {
                    "date_histogram": {
                        "field": "@timestamp",
                        "fixed_interval": f"{int(self._bucket.total_seconds())}s",
                        "min_doc_count": 0,
                        "extended_bounds": {"min": start, "max": last.isoformat()},
                    }
                }
            },
        }


def _merge_gaps(
    empty_starts: list[datetime], bucket: timedelta, window: TimeWindow
) -> tuple[TimeWindow, ...]:
    gaps: list[TimeWindow] = []
    for start in sorted(empty_starts):
        candidate = TimeWindow(start, start + bucket).intersection(window)
        if candidate is None:
            continue
        if gaps and gaps[-1].end >= candidate.start:
            gaps[-1] = TimeWindow(gaps[-1].start, max(gaps[-1].end, candidate.end))
        else:
            gaps.append(candidate)
    return tuple(gaps)
