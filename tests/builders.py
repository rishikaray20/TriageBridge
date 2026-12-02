"""Builders for domain objects with sensible defaults (synthetic data only, ADR 0008)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from triagebench.domain.alert import Alert, SourceSystem
from triagebench.domain.entities import Host, IpAddress
from triagebench.domain.ground_truth import GroundTruthLabel
from triagebench.domain.provenance import Provenance
from triagebench.domain.scenario import Scenario
from triagebench.domain.telemetry import EventDataset, FieldValue, TelemetryEvent
from triagebench.domain.time import TimeWindow

T0 = datetime(2030, 3, 1, tzinfo=UTC)
WINDOW = TimeWindow(T0, T0 + timedelta(days=2))
WEB = Host("web-1", IpAddress("10.0.0.10"))
DB = Host("db-1", IpAddress("10.0.0.20"))


def scenario(name: str = "lab", hosts: tuple[Host, ...] = (WEB, DB)) -> Scenario:
    """A two-day scenario with two hosts."""
    return Scenario(name=name, window=WINDOW, hosts=hosts)


def alert(  # noqa: PLR0913 - a builder exposes every field it lets tests override
    alert_id: str = "a-1",
    *,
    at: datetime = T0 + timedelta(hours=1),
    rule_id: str = "5710",
    groups: tuple[str, ...] = ("sshd", "authentication_failed"),
    host: Host = WEB,
    scenario_id: str = "lab",
    source: SourceSystem = SourceSystem.WAZUH,
    line: int = 1,
    file: str = "lab_wazuh.json",
    description: str = "sshd: attempt to login using a non-existent user",
) -> Alert:
    """A Wazuh-like alert."""
    return Alert(
        id=alert_id,
        timestamp=at,
        rule_id=rule_id,
        rule_description=description,
        rule_groups=groups,
        severity_level=5,
        host=host,
        scenario_id=scenario_id,
        source_system=source,
        provenance=Provenance("SYNTH-ADS", "1", file, line),
        raw={"rule": {"id": rule_id, "groups": list(groups)}, "agent": {"ip": "10.0.0.10"}},
    )


def event(
    event_id: str = "e-1",
    *,
    at: datetime = T0 + timedelta(hours=1),
    dataset: EventDataset = EventDataset.AUTH,
    host: Host = WEB,
    fields: dict[str, FieldValue] | None = None,
    line: int = 1,
) -> TelemetryEvent:
    """A normalised telemetry event."""
    return TelemetryEvent(
        event_id=event_id,
        timestamp=at,
        scenario_id="lab",
        dataset=dataset,
        host=host,
        message="Failed password for root from 10.9.9.9 port 4242 ssh2",
        provenance=Provenance("SYNTH-LDS", "1", "gather/web-1/logs/auth.log", line),
        fields=fields if fields is not None else {"source.ip": "10.9.9.9", "user.name": "root"},
    )


def label(
    alert_id: str, *, attack: bool, method: str = "m-v1", step: str | None = None
) -> GroundTruthLabel:
    """A label; attack labels default to step `scan`."""
    return GroundTruthLabel(
        alert_id=alert_id,
        scenario_id="lab",
        is_attack=attack,
        label_source="synthetic",
        labelling_method_version=method,
        attack_step=(step or "scan") if attack else None,
    )
