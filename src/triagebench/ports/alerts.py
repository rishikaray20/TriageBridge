"""Ports for reading and storing alerts."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from typing import Protocol

from triagebench.domain.alert import Alert
from triagebench.domain.scenario import Scenario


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
