"""OpenSearch implementation of `CoverageInspector`.

For each source, counts events in the window (a `filter` aggregation) and finds empty
fixed-size buckets with a `date_histogram` (`min_doc_count: 0`). Buckets are aligned to the
epoch; a bucket that the window cuts is judged over its whole period, so a few empty minutes
at a window edge are not reported as a gap when the source logged earlier in that bucket.
Empty buckets are clipped to the window and consecutive ones merged into one gap. Bucket
size is configurable (`coverage.bucket_minutes`).

Request-driven sources (web and mail logs) are silent when nobody uses the service: on the
dev telemetry they are quiet for up to 19 h (apache.access, mail.syslog) and 24 h
(apache.error) while the hosts keep logging (docs/notes/coverage_calibration.md). For such a
source a quiet run no longer than its `quiet_tolerance` is not a gap: collection is not in
doubt, only traffic is absent (ADR 0023). Continuous sources keep the bucket rule. A source
with no event at all in the window is never covered.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime, timedelta

from triagebench.adapters.opensearch.gateway import OpenSearchGateway
from triagebench.adapters.opensearch.mappings import Body, IndexNames
from triagebench.adapters.opensearch.telemetry import scope_filters
from triagebench.domain.coverage import CoverageReport, SourceCoverage
from triagebench.domain.telemetry import EventDataset
from triagebench.domain.time import TimeWindow


class OpenSearchCoverageInspector:
    """Reports event counts and gaps per source for a host and window."""

    def __init__(
        self,
        gateway: OpenSearchGateway,
        names: IndexNames,
        bucket: timedelta,
        quiet_tolerance: Mapping[EventDataset, timedelta] | None = None,
    ) -> None:
        """Wire the gateway, index naming, the gap granularity and per-source tolerances."""
        self._gateway = gateway
        self._names = names
        self._bucket = bucket
        self._quiet = dict(quiet_tolerance or {})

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
        count = int(response["aggregations"]["in_window"]["doc_count"])
        buckets = response["aggregations"]["per_bucket"]["buckets"]
        empty = [
            datetime.fromtimestamp(int(bucket["key"]) / 1000, tz=UTC)
            for bucket in buckets
            if int(bucket["doc_count"]) == 0
        ]
        gaps = _merge_gaps(empty, self._bucket, window) if count else ()
        gaps = drop_quiet(gaps, self._quiet.get(source))
        return SourceCoverage(source=source, window=window, event_count=count, gaps=gaps, host=host)

    def _body(self, window: TimeWindow, source: EventDataset, host: str | None) -> Body:
        outer = aligned(window, self._bucket)
        start, end = outer.start.isoformat(), outer.end.isoformat()
        last = outer.end - timedelta(milliseconds=1)
        in_window = {
            "range": {"@timestamp": {"gte": window.start.isoformat(), "lt": window.end.isoformat()}}
        }
        return {
            "size": 0,
            "track_total_hits": False,
            "query": {"bool": {"filter": scope_filters(start, end, [source.value], host)}},
            "aggs": {
                "in_window": {"filter": in_window},
                "per_bucket": {
                    "date_histogram": {
                        "field": "@timestamp",
                        "fixed_interval": f"{int(self._bucket.total_seconds())}s",
                        "min_doc_count": 0,
                        "extended_bounds": {"min": start, "max": last.isoformat()},
                    }
                },
            },
        }


def aligned(window: TimeWindow, bucket: timedelta) -> TimeWindow:
    """`window` widened to whole epoch-aligned buckets."""
    step = bucket.total_seconds()
    start = window.start.timestamp() // step * step
    end = -(-window.end.timestamp() // step) * step
    return TimeWindow(datetime.fromtimestamp(start, tz=UTC), datetime.fromtimestamp(end, tz=UTC))


def drop_quiet(gaps: tuple[TimeWindow, ...], tolerance: timedelta | None) -> tuple[TimeWindow, ...]:
    """Gaps longer than `tolerance` (all gaps when there is no tolerance)."""
    if tolerance is None:
        return gaps
    return tuple(gap for gap in gaps if gap.duration > tolerance)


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
