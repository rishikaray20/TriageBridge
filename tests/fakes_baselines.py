"""Fakes for the classical baselines: alert search, catalogue and a fixed-score classifier."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence

from tests.builders import WINDOW
from triagebench.domain.alert import Alert
from triagebench.domain.errors import NotFoundError
from triagebench.domain.scenario import Scenario
from triagebench.domain.time import TimeWindow
from triagebench.ports.alerts import AlertSearchResult
from triagebench.ports.classifier import TrainedClassifier


class InMemoryAlertSearch:
    """`AlertSearch` over a list of alerts (window `[start, end)`, exact host name)."""

    def __init__(self, alerts: Sequence[Alert]) -> None:
        """Serve `alerts`."""
        self._alerts = sorted(alerts, key=lambda a: a.timestamp)
        self.calls: list[tuple[str, TimeWindow, str | None, int]] = []

    def get_alert(self, scenario_id: str, alert_id: str) -> Alert:
        """Return one alert or raise `NotFoundError`."""
        for item in self._alerts:
            if item.scenario_id == scenario_id and item.id == alert_id:
                return item
        raise NotFoundError(alert_id)

    def search_alerts(
        self,
        scenario_id: str,
        window: TimeWindow,
        host: str | None = None,
        text: str | None = None,
        limit: int = 20,
    ) -> AlertSearchResult:
        """Alerts of the scenario in the window, optionally on one host."""
        self.calls.append((scenario_id, window, host, limit))
        matches = [
            a
            for a in self._alerts
            if a.scenario_id == scenario_id
            and window.contains(a.timestamp)
            and (host is None or a.host.name == host)
            and (text is None or text in a.rule_description)
        ]
        return AlertSearchResult(tuple(matches[:limit]), len(matches))


class FailingAlertSearch(InMemoryAlertSearch):
    """`AlertSearch` whose searches raise the given error."""

    def __init__(self, error: Exception) -> None:
        """Raise `error` on every search."""
        super().__init__(())
        self._error = error

    def search_alerts(
        self,
        scenario_id: str,  # noqa: ARG002
        window: TimeWindow,  # noqa: ARG002
        host: str | None = None,  # noqa: ARG002
        text: str | None = None,  # noqa: ARG002
        limit: int = 20,  # noqa: ARG002
    ) -> AlertSearchResult:
        """Raise."""
        raise self._error


class FixedScoreClassifier:
    """`AlertClassifier` that returns `score(row)` and records the rows it saw."""

    def __init__(
        self,
        feature_names: tuple[str, ...],
        metadata: Mapping[str, object],
        score: Callable[[Sequence[float]], float] = lambda _row: 0.5,
        threshold: float = 0.5,
    ) -> None:
        """Describe the fake model."""
        self._info = TrainedClassifier("f" * 64, feature_names, {}, threshold, metadata)
        self._score = score
        self.rows: list[tuple[float, ...]] = []

    @property
    def info(self) -> TrainedClassifier:
        """The fake model's info."""
        return self._info

    def predict_proba(self, rows: Sequence[Sequence[float]]) -> tuple[float, ...]:
        """Score each row."""
        self.rows.extend(tuple(row) for row in rows)
        return tuple(self._score(row) for row in rows)


class InMemoryScenarioCatalog:
    """`ScenarioCatalog` that knows the given scenario names (no hosts)."""

    def __init__(self, names: Sequence[str]) -> None:
        """Know `names`."""
        self._names = tuple(names)
        self.requested: list[str] = []

    def names(self) -> tuple[str, ...]:
        """Configured names."""
        return self._names

    def get(self, name: str) -> Scenario:
        """A scenario with the shared synthetic window."""
        self.requested.append(name)
        if name not in self._names:
            raise NotFoundError(name)
        return Scenario(name=name, window=WINDOW)
