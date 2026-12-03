"""Ports for reading and storing alerts."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from typing import Protocol

from triagebench.domain.alert import Alert
from triagebench.domain.scenario import Scenario
from triagebench.domain.time import TimeWindow


class AlertSource(Protocol):
    """Yields the alerts of one scenario in a stable order."""

    def iter_alerts(self, scenario: Scenario) -> Iterator[Alert]:
        """Yield every alert of `scenario`, in the same order on every call."""
        ...


class AlertWriter(Protocol):
    """Stores alerts idempotently, keyed by `Alert.id`."""

    def write_alerts(self, scenario: Scenario, alerts: Iterable[Alert]) -> int:
        """Store `alerts` for `scenario` and return how many were written."""
        ...


@dataclass(frozen=True, slots=True)
class AlertSearchResult:
    """Alerts matching a search (time order) and the total number of matches."""

    alerts: tuple[Alert, ...]
    total: int


class AlertSearch(Protocol):
    """Looks up alerts in the SIEM's alert index (never ground truth)."""

    def get_alert(self, scenario_id: str, alert_id: str) -> Alert:
        """Return one alert; raise `NotFoundError` if it does not exist."""
        ...

    def search_alerts(
        self,
        scenario_id: str,
        window: TimeWindow,
        host: str | None = None,
        text: str | None = None,
        limit: int = 20,
    ) -> AlertSearchResult:
        """Alerts of a scenario in `window`, optionally on one host or matching `text`."""
        ...
