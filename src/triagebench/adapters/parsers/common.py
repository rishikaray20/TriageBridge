"""Helpers shared by the log parsers."""

from __future__ import annotations

import ipaddress
from datetime import UTC, datetime

from triagebench.domain.telemetry import FieldValue
from triagebench.domain.time import TimeWindow


def to_int(value: object) -> int | None:
    """Return `value` as an int, or None if it is not an integer."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().lstrip("-").isdigit():
        return int(value)
    return None


def is_ip(value: str) -> bool:
    """True if `value` is a literal IPv4 or IPv6 address."""
    try:
        ipaddress.ip_address(value)
    except ValueError:
        return False
    return True


def put(fields: dict[str, FieldValue], name: str, value: FieldValue | None) -> None:
    """Set `fields[name]` unless `value` is None or an empty string."""
    if value is None or value == "":
        return
    fields[name] = value


def put_ip(fields: dict[str, FieldValue], name: str, value: object) -> None:
    """Set an IP field only if `value` is a valid address."""
    if isinstance(value, str) and is_ip(value):
        fields[name] = str(ipaddress.ip_address(value))


def split_host_port(value: str) -> tuple[str, int | None]:
    """Split `1.2.3.4:80`, `[::1]:80` or `::1` into address and optional port."""
    if value.startswith("["):
        host, _, rest = value[1:].partition("]")
        return host, to_int(rest.lstrip(":"))
    if value.count(":") == 1:
        host, _, port = value.partition(":")
        return host, to_int(port)
    return value, None


def infer_year(month: int, day: int, clock: str, window: TimeWindow) -> datetime | None:
    """Resolve a year-less syslog timestamp (UTC) against the scenario window (ADR 0010).

    Picks, among the years around the window, the candidate inside the window, or otherwise
    the one closest to it. Returns None for impossible dates.
    """
    hour, minute, second = (int(part) for part in clock.split(":"))
    candidates: list[datetime] = []
    for year in range(window.start.year - 1, window.end.year + 2):
        try:
            candidates.append(datetime(year, month, day, hour, minute, second, tzinfo=UTC))
        except ValueError:
            continue
    if not candidates:
        return None
    return min(candidates, key=lambda moment: _distance(moment, window))


def _distance(moment: datetime, window: TimeWindow) -> float:
    if window.contains(moment):
        return 0.0
    edge = window.start if moment < window.start else window.end
    return abs((moment - edge).total_seconds())
