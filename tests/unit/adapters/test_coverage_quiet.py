"""Quiet tolerance of request-driven sources in the coverage inspector (ADR 0023)."""

from __future__ import annotations

from datetime import timedelta
from typing import Any, cast

import pytest

from tests.builders import T0
from triagebench.adapters.opensearch.coverage import OpenSearchCoverageInspector, drop_quiet
from triagebench.adapters.opensearch.gateway import OpenSearchGateway
from triagebench.adapters.opensearch.mappings import IndexNames
from triagebench.domain.telemetry import EventDataset
from triagebench.domain.time import TimeWindow

pytestmark = pytest.mark.unit

HOUR = timedelta(hours=1)
WINDOW = TimeWindow(T0, T0 + 6 * HOUR)


def test_drop_quiet_keeps_only_runs_longer_than_the_tolerance() -> None:
    short = TimeWindow(T0, T0 + 2 * HOUR)
    long = TimeWindow(T0 + 3 * HOUR, T0 + 6 * HOUR)
    assert drop_quiet((short, long), None) == (short, long)
    assert drop_quiet((short, long), 2 * HOUR) == (long,)
    assert drop_quiet((short, long), 3 * HOUR) == ()


class StubGateway:
    """Answers the coverage query with one event in hour 0 and five empty hours."""

    def __init__(self, counts: list[int]) -> None:
        self._counts = counts

    def index_exists(self, index: str) -> bool:  # noqa: ARG002 - the stub has every index
        return True

    def search(self, index: str, body: object) -> dict[str, Any]:  # noqa: ARG002
        # Any: the stub mirrors the untyped OpenSearch response JSON.
        buckets = [
            {"key": int((T0 + n * HOUR).timestamp() * 1000), "doc_count": c}
            for n, c in enumerate(self._counts)
        ]
        return {
            "aggregations": {
                "in_window": {"doc_count": sum(self._counts)},
                "per_bucket": {"buckets": buckets},
            }
        }


def _inspector(counts: list[int], tolerance: timedelta | None) -> OpenSearchCoverageInspector:
    gateway = cast("OpenSearchGateway", StubGateway(counts))
    quiet = {EventDataset.APACHE_ACCESS: tolerance} if tolerance else None
    return OpenSearchCoverageInspector(gateway, IndexNames(""), HOUR, quiet)


@pytest.mark.parametrize(
    ("tolerance", "complete"), [(None, False), (4 * HOUR, False), (5 * HOUR, True)]
)
def test_quiet_hours_of_a_request_driven_source(
    tolerance: timedelta | None, complete: bool
) -> None:
    sources = (EventDataset.APACHE_ACCESS,)
    report = _inspector([3, 0, 0, 0, 0, 0], tolerance).inspect("lab", WINDOW, sources, "web")
    assert report.is_complete is complete


def test_no_event_at_all_is_never_covered() -> None:
    sources = (EventDataset.APACHE_ACCESS,)
    report = _inspector([0] * 6, 24 * HOUR).inspect("lab", WINDOW, sources, "web")
    assert not report.is_complete


def test_tolerance_applies_only_to_its_source() -> None:
    sources = (EventDataset.SYSLOG,)
    report = _inspector([3, 0, 0, 0, 0, 0], 24 * HOUR).inspect("lab", WINDOW, sources, "web")
    assert not report.is_complete
