from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone

import pytest

from tests.builders import T0, WINDOW
from triagebench.domain.entities import Host, IpAddress, Process, User
from triagebench.domain.errors import InvariantViolationError
from triagebench.domain.time import TimeWindow, ensure_utc, from_epoch

pytestmark = pytest.mark.unit


class TestTimeWindow:
    def test_rejects_naive_datetimes(self) -> None:
        with pytest.raises(InvariantViolationError, match="timezone-aware"):
            TimeWindow(datetime(2030, 1, 1), datetime(2030, 1, 2, tzinfo=UTC))  # noqa: DTZ001

    @pytest.mark.parametrize("delta", [timedelta(0), timedelta(seconds=-1)])
    def test_requires_start_before_end(self, delta: timedelta) -> None:
        with pytest.raises(InvariantViolationError, match="before end"):
            TimeWindow(T0, T0 + delta)

    def test_normalises_offsets_to_utc(self) -> None:
        plus_two = timezone(timedelta(hours=2))
        window = TimeWindow(
            datetime(2030, 1, 1, 2, tzinfo=plus_two), datetime(2030, 1, 1, 3, tzinfo=plus_two)
        )
        assert window.start == datetime(2030, 1, 1, 0, tzinfo=UTC)
        assert window.start.tzinfo == UTC

    def test_contains_is_half_open(self) -> None:
        assert WINDOW.contains(WINDOW.start)
        assert not WINDOW.contains(WINDOW.end)
        assert WINDOW.contains(WINDOW.end - timedelta(microseconds=1))

    def test_overlap_and_intersection(self) -> None:
        later = TimeWindow(T0 + timedelta(days=1), T0 + timedelta(days=3))
        disjoint = TimeWindow(T0 + timedelta(days=5), T0 + timedelta(days=6))
        assert WINDOW.overlaps(later)
        assert WINDOW.intersection(later) == TimeWindow(T0 + timedelta(days=1), WINDOW.end)
        assert WINDOW.intersection(disjoint) is None
        assert not WINDOW.overlaps(TimeWindow(WINDOW.end, WINDOW.end + timedelta(hours=1)))

    def test_split_covers_window_and_last_bucket_may_be_short(self) -> None:
        window = TimeWindow(T0, T0 + timedelta(minutes=150))
        buckets = window.split(timedelta(hours=1))
        assert [b.duration for b in buckets] == [
            timedelta(hours=1),
            timedelta(hours=1),
            timedelta(minutes=30),
        ]
        assert buckets[0].start == window.start
        assert buckets[-1].end == window.end

    def test_split_rejects_non_positive_step(self) -> None:
        with pytest.raises(InvariantViolationError):
            WINDOW.split(timedelta(0))

    def test_around_and_duration_and_str(self) -> None:
        window = TimeWindow.around(T0, timedelta(minutes=5), timedelta(minutes=10))
        assert window.duration == timedelta(minutes=15)
        assert str(window).startswith("2030-02-28T23:55:00+00:00/")

    def test_helpers(self) -> None:
        assert from_epoch(0) == datetime(1970, 1, 1, tzinfo=UTC)
        assert ensure_utc(T0) is not None


class TestEntities:
    def test_ip_is_canonicalised(self) -> None:
        assert IpAddress(" 2001:DB8::1 ").value == "2001:db8::1"
        assert IpAddress("10.1.2.3").version == 4
        assert IpAddress("10.1.2.3").is_private
        assert str(IpAddress("8.8.8.8")) == "8.8.8.8"

    def test_invalid_ip(self) -> None:
        with pytest.raises(InvariantViolationError):
            IpAddress("999.1.1.1")

    @pytest.mark.parametrize("name", ["", "  ", "bad name", "-leading"])
    def test_invalid_host_names(self, name: str) -> None:
        with pytest.raises(InvariantViolationError):
            Host(name)

    def test_host_str(self) -> None:
        assert str(Host("web-1")) == "web-1"

    def test_user_and_process(self) -> None:
        assert User(" alice ").name == "alice"
        assert Process("sshd", 12).pid == 12
        with pytest.raises(InvariantViolationError):
            Process("sshd", -1)
        with pytest.raises(InvariantViolationError):
            User("")
