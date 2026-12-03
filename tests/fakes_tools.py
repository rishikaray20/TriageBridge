"""In-memory fakes of the ports the investigation tools use.

They honour the same contracts as the OpenSearch adapters (`tests/contracts/tools.py`):
empty results always carry coverage, unknown fields are UNSUPPORTED, `text` needs every
word in the message (case-insensitive), `any_of` needs at least one of its filters.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta

from tests.builders import DB, T0, WEB, alert, event
from triagebench.application.tools.defaults import default_tools
from triagebench.application.tools.registry import ToolRegistry
from triagebench.domain.alert import Alert
from triagebench.domain.coverage import CoverageReport, SourceCoverage
from triagebench.domain.entities import Host
from triagebench.domain.errors import NotFoundError
from triagebench.domain.investigation import InvestigationContext
from triagebench.domain.query import (
    CountResult,
    FieldCount,
    FieldFilter,
    QueryResult,
    QueryStatus,
    TelemetryQuerySpec,
)
from triagebench.domain.telemetry import (
    ECS_FIELDS,
    EventDataset,
    FieldType,
    FieldValue,
    TelemetryEvent,
)
from triagebench.domain.time import TimeWindow
from triagebench.ports.alerts import AlertSearchResult
from triagebench.ports.tools import AssetInfo, InvestigationTool

_CORE = frozenset({"host.name", "host.ip", "event.dataset", "log.file.path"})
_WORD = re.compile(r"\w+")


def words(text: str) -> set[str]:
    """Lower-cased word tokens (a stand-in for the standard analyser)."""
    return {token.lower() for token in _WORD.findall(text)}


def value_of(event: TelemetryEvent, name: str) -> object:
    """A field of `event`, including the core fields the adapter can query."""
    core: dict[str, object] = {
        "host.name": event.host.name,
        "host.ip": event.host.ip.value if event.host.ip else None,
        "event.dataset": event.dataset.value,
        "log.file.path": event.provenance.file,
    }
    return core[name] if name in core else event.fields.get(name)


def _matches(event: TelemetryEvent, item: FieldFilter) -> bool:
    return value_of(event, item.field) == item.value


class FakeCoverageInspector:
    """`CoverageInspector` over a list of events, with epoch-aligned buckets like OpenSearch."""

    def __init__(
        self, events: Sequence[TelemetryEvent], bucket: timedelta = timedelta(hours=1)
    ) -> None:
        """Serve coverage of `events`; `fail` makes every call raise."""
        self.events = list(events)
        self.bucket = bucket
        self.fail: Exception | None = None
        self.calls = 0

    def inspect(
        self,
        scenario_id: str,
        window: TimeWindow,
        sources: tuple[EventDataset, ...],
        host: str | None = None,
    ) -> CoverageReport:
        """Per-source counts and gaps within `window`."""
        self.calls += 1
        if self.fail is not None:
            raise self.fail
        entries = tuple(self._entry(scenario_id, window, source, host) for source in sources)
        return CoverageReport(window=window, entries=entries, bucket=self.bucket)

    def _entry(
        self, scenario_id: str, window: TimeWindow, source: EventDataset, host: str | None
    ) -> SourceCoverage:
        times = [
            e.timestamp
            for e in self.events
            if e.scenario_id == scenario_id
            and e.dataset is source
            and (host is None or e.host.name == host)
        ]
        count = sum(1 for t in times if window.contains(t))
        gaps = self._gaps(window, times) if count else ()
        return SourceCoverage(source, window, count, gaps, host)

    def _gaps(self, window: TimeWindow, times: list[datetime]) -> tuple[TimeWindow, ...]:
        """Whole epoch-aligned buckets without events, clipped to `window` and merged."""
        step = int(self.bucket.total_seconds())
        gaps: list[TimeWindow] = []
        cursor = int(window.start.timestamp()) // step * step
        while cursor < window.end.timestamp():
            bucket = TimeWindow(
                datetime.fromtimestamp(cursor, tz=UTC),
                datetime.fromtimestamp(cursor + step, tz=UTC),
            )
            part = bucket.intersection(window)
            if part is not None and not any(bucket.contains(t) for t in times):
                if gaps and gaps[-1].end >= part.start:
                    gaps[-1] = TimeWindow(gaps[-1].start, part.end)
                else:
                    gaps.append(part)
            cursor += step
        return tuple(gaps)


class FakeTelemetryQuery:
    """`TelemetryQuery` over a list of events."""

    def __init__(self, events: Sequence[TelemetryEvent], coverage: FakeCoverageInspector) -> None:
        """Serve `events`; empty results ask `coverage`. `fail` makes calls raise."""
        self.events = list(events)
        self.coverage = coverage
        self.fail: Exception | None = None
        self.specs: list[TelemetryQuerySpec] = []

    def search(self, spec: TelemetryQuerySpec) -> QueryResult:
        """Filter, sort and cap like the OpenSearch adapter."""
        self._record(spec)
        unknown = self._unknown(spec)
        if unknown:
            return QueryResult.unsupported(spec, f"unsupported fields: {unknown}")
        matching = sorted(self._matching(spec), key=lambda e: (e.timestamp, e.event_id))
        if spec.newest_first:
            matching.reverse()
        if not matching:
            return QueryResult.empty(spec, self._inspect(spec))
        return QueryResult.hit(spec, tuple(matching[: spec.limit]), len(matching))

    def count_by(self, spec: TelemetryQuerySpec, field: str, top: int = 10) -> CountResult:
        """Count matching events by `field` (top values, most frequent first)."""
        self._record(spec)
        unknown = self._unknown(spec, field)
        if unknown or ECS_FIELDS.get(field) is FieldType.TEXT:
            return CountResult(
                QueryStatus.UNSUPPORTED, spec, field, detail=f"unsupported: {unknown}"
            )
        matching = self._matching(spec)
        if not matching:
            coverage = self._inspect(spec)
            status = (
                QueryStatus.EMPTY_WITH_COVERAGE
                if coverage.is_complete
                else QueryStatus.EMPTY_NO_COVERAGE
            )
            return CountResult(status, spec, field, coverage=coverage)
        counts = Counter(
            str(value_of(e, field)) for e in matching if value_of(e, field) is not None
        )
        ranked = sorted(counts.items(), key=lambda item: (-item[1], item[0]))[:top]
        buckets = tuple(FieldCount(value, count) for value, count in ranked)
        return CountResult(QueryStatus.HIT, spec, field, buckets=buckets, total=len(matching))

    def _record(self, spec: TelemetryQuerySpec) -> None:
        self.specs.append(spec)
        if self.fail is not None:
            raise self.fail

    def _inspect(self, spec: TelemetryQuerySpec) -> CoverageReport:
        return self.coverage.inspect(spec.scenario_id, spec.window, spec.sources, spec.host)

    @staticmethod
    def _unknown(spec: TelemetryQuerySpec, *extra: str) -> list[str]:
        named = [f.field for f in (*spec.filters, *spec.any_of)] + list(extra)
        return sorted({n for n in named if n not in ECS_FIELDS and n not in _CORE})

    def _matching(self, spec: TelemetryQuerySpec) -> list[TelemetryEvent]:
        wanted = words(spec.text) if spec.text else set()
        return [
            e
            for e in self.events
            if e.scenario_id == spec.scenario_id
            and e.dataset in spec.sources
            and spec.window.contains(e.timestamp)
            and (spec.host is None or e.host.name == spec.host)
            and all(_matches(e, f) for f in spec.filters)
            and (not spec.any_of or any(_matches(e, f) for f in spec.any_of))
            and wanted <= words(e.message)
        ]


class FakeAlertSearch:
    """`AlertSearch` over a list of alerts."""

    def __init__(self, alerts: Iterable[Alert]) -> None:
        """Serve `alerts`; `fail` makes calls raise."""
        self.alerts = list(alerts)
        self.fail: Exception | None = None

    def get_alert(self, scenario_id: str, alert_id: str) -> Alert:
        """One alert by id, else `NotFoundError`."""
        self._check()
        for found in self.alerts:
            if found.scenario_id == scenario_id and found.id == alert_id:
                return found
        msg = f"alert {alert_id!r} not found"
        raise NotFoundError(msg)

    def search_alerts(
        self,
        scenario_id: str,
        window: TimeWindow,
        host: str | None = None,
        text: str | None = None,
        limit: int = 20,
    ) -> AlertSearchResult:
        """Alerts in `window`, time then id order."""
        self._check()
        wanted = words(text) if text else set()
        found = sorted(
            (
                a
                for a in self.alerts
                if a.scenario_id == scenario_id
                and window.contains(a.timestamp)
                and (host is None or a.host.name == host)
                and wanted <= words(a.rule_description)
            ),
            key=lambda a: (a.timestamp, a.id),
        )
        return AlertSearchResult(alerts=tuple(found[:limit]), total=len(found))

    def _check(self) -> None:
        if self.fail is not None:
            raise self.fail


class FakeAssetDirectory:
    """`AssetDirectory` over a dict of documented assets (keyed by name and by IP)."""

    def __init__(self, assets: Iterable[AssetInfo] = (), scenario_id: str = "lab") -> None:
        """Document `assets` for one scenario; `fail` makes lookups raise."""
        self.scenario_id = scenario_id
        self.assets = list(assets)
        self.fail: Exception | None = None

    def lookup(self, scenario_id: str, host_or_ip: str) -> AssetInfo | None:
        """The asset with this name or IP in the scenario, else None."""
        if self.fail is not None:
            raise self.fail
        if scenario_id != self.scenario_id:
            return None
        return next((a for a in self.assets if host_or_ip in {a.name, a.ip}), None)


# ---------------------------------------------------------------- a small synthetic world

HOUR = timedelta(hours=1)


def lab_event(
    event_id: str,
    at: datetime,
    dataset: EventDataset,
    host: Host,
    message: str,
    fields: dict[str, FieldValue] | None = None,
) -> TelemetryEvent:
    """A synthetic event with a chosen message."""
    return replace(
        event(event_id, at=at, dataset=dataset, host=host, fields=fields or {}), message=message
    )


def world_events() -> list[TelemetryEvent]:
    """Two days of synthetic telemetry on `web-1` and `db-1`.

    `system.auth` on web-1 is complete (one SSH failure per hour); `apache.access` on web-1
    is complete; `system.kernel` on web-1 only covers the first 10 hours; `suricata.eve` has
    a few flows to web-1; db-1 has auth events every hour (logins of `alice`).
    """
    events: list[TelemetryEvent] = []
    for h in range(48):
        at = T0 + h * HOUR + timedelta(minutes=5)
        events.append(
            lab_event(
                f"auth-web-{h}",
                at,
                EventDataset.AUTH,
                WEB,
                f"Failed password for root from 10.9.9.9 port {4000 + h} ssh2",
                {
                    "source.ip": "10.9.9.9",
                    "user.name": "root",
                    "event.action": "ssh-login-password",
                    "event.outcome": "failure",
                    "process.name": "sshd",
                },
            )
        )
        events.append(
            lab_event(
                f"web-{h}",
                at + timedelta(minutes=1),
                EventDataset.APACHE_ACCESS,
                WEB,
                f'10.0.0.20 - - "GET /index.php?page={h} HTTP/1.1" 200 512',
                {
                    "source.ip": "10.0.0.20",
                    "http.response.status_code": 200,
                    "url.original": f"/index.php?page={h}",
                },
            )
        )
        events.append(
            lab_event(
                f"auth-db-{h}",
                at + timedelta(minutes=2),
                EventDataset.AUTH,
                DB,
                "pam_unix(sshd:session): session opened for user alice",
                {"user.name": "alice", "event.action": "session-opened", "process.name": "sshd"},
            )
        )
    for h in range(10):
        events.append(
            lab_event(f"kern-{h}", T0 + h * HOUR, EventDataset.KERNEL, WEB, "kernel: eth0 link up")
        )
    for h in (20, 25, 29):
        events.append(
            lab_event(
                f"flow-{h}",
                T0 + h * HOUR,
                EventDataset.SURICATA_EVE,
                WEB,
                "flow tcp 10.9.9.9 -> 10.0.0.10:22",
                {
                    "source.ip": "10.9.9.9",
                    "destination.ip": "10.0.0.10",
                    "destination.port": 22,
                    "event.action": "flow",
                },
            )
        )
    return events


ALERT_AT = T0 + 30 * HOUR
CONTEXT_ALERT = alert("a-self", at=ALERT_AT)


def world_alerts() -> list[Alert]:
    """The investigated alert and some neighbours (one beyond the 1 h look-ahead)."""
    return [
        CONTEXT_ALERT,
        alert("a-before", at=ALERT_AT - 2 * HOUR, line=2),
        alert(
            "a-db", at=ALERT_AT - HOUR, host=DB, line=3, description="sshd: authentication success"
        ),
        alert("a-future", at=ALERT_AT + 5 * HOUR, line=4),
        alert("a-old", at=ALERT_AT - 30 * HOUR, line=5),
    ]


WEB_ASSET = AssetInfo(name="web-1", role="company web server", zone="dmz", ip="10.0.0.10")


@dataclass
class ToolWorld:
    """Fakes, tools and the context of the synthetic world."""

    coverage: FakeCoverageInspector
    telemetry: FakeTelemetryQuery
    alerts: FakeAlertSearch
    assets: FakeAssetDirectory
    tools: list[InvestigationTool]
    context: InvestigationContext

    @property
    def registry(self) -> ToolRegistry:
        """A registry over all tools."""
        return ToolRegistry(self.tools)

    def tool(self, name: str) -> InvestigationTool:
        """The tool called `name`."""
        return next(t for t in self.tools if t.name == name)

    def fail_all(self, error: Exception) -> None:
        """Make every backend raise `error`."""
        for fake in (self.coverage, self.telemetry, self.alerts, self.assets):
            fake.fail = error


def tool_world(max_rows: int = 20, max_chars: int = 2400) -> ToolWorld:
    """Build the synthetic world with all default tools."""
    events = world_events()
    coverage = FakeCoverageInspector(events)
    telemetry = FakeTelemetryQuery(events, coverage)
    alerts = FakeAlertSearch(world_alerts())
    assets = FakeAssetDirectory([WEB_ASSET])
    tools = default_tools(telemetry, coverage, alerts, assets, max_rows, max_chars)
    return ToolWorld(
        coverage, telemetry, alerts, assets, tools, InvestigationContext(CONTEXT_ALERT)
    )
