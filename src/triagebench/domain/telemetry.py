"""Normalised telemetry events with ECS-style field names.

`ECS_FIELDS` is the single allowlist of event fields. Index mappings are generated from it,
so a field that is not listed here cannot reach the SIEM (ADR 0009). The mapping from each
log format to these fields is documented in `docs/notes/field_mapping.md`.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from types import MappingProxyType

from triagebench.domain.entities import Host
from triagebench.domain.errors import InvariantViolationError
from triagebench.domain.provenance import Provenance
from triagebench.domain.scenario import validate_scenario_name
from triagebench.domain.time import ensure_utc

type FieldValue = str | int | float | bool


class FieldType(StrEnum):
    """Storage type of an ECS field."""

    KEYWORD = "keyword"
    TEXT = "text"
    IP = "ip"
    LONG = "long"


ECS_FIELDS: Mapping[str, FieldType] = MappingProxyType(
    {
        "event.action": FieldType.KEYWORD,
        "event.outcome": FieldType.KEYWORD,
        "event.kind": FieldType.KEYWORD,
        "log.level": FieldType.KEYWORD,
        "source.ip": FieldType.IP,
        "source.port": FieldType.LONG,
        "source.bytes": FieldType.LONG,
        "source.packets": FieldType.LONG,
        "destination.ip": FieldType.IP,
        "destination.port": FieldType.LONG,
        "destination.bytes": FieldType.LONG,
        "destination.packets": FieldType.LONG,
        "network.transport": FieldType.KEYWORD,
        "network.protocol": FieldType.KEYWORD,
        "network.community_id": FieldType.KEYWORD,
        "user.name": FieldType.KEYWORD,
        "user.id": FieldType.KEYWORD,
        "user.target.name": FieldType.KEYWORD,
        "process.name": FieldType.KEYWORD,
        "process.pid": FieldType.LONG,
        "process.executable": FieldType.KEYWORD,
        "url.original": FieldType.KEYWORD,
        "url.domain": FieldType.KEYWORD,
        "http.request.method": FieldType.KEYWORD,
        "http.request.referrer": FieldType.KEYWORD,
        "http.response.status_code": FieldType.LONG,
        "http.response.body.bytes": FieldType.LONG,
        "http.version": FieldType.KEYWORD,
        "user_agent.original": FieldType.KEYWORD,
        "dns.question.name": FieldType.KEYWORD,
        "dns.question.type": FieldType.KEYWORD,
        "dns.type": FieldType.KEYWORD,
        "dns.resolved_ip": FieldType.IP,
        "tls.client.server_name": FieldType.KEYWORD,
        "rule.id": FieldType.KEYWORD,
        "rule.name": FieldType.KEYWORD,
        "rule.category": FieldType.KEYWORD,
        "file.path": FieldType.KEYWORD,
        "error.code": FieldType.KEYWORD,
    }
)


class EventDataset(StrEnum):
    """Log types (ECS `event.dataset`). New parsers add members here."""

    SYSLOG = "system.syslog"
    AUTH = "system.auth"
    KERNEL = "system.kernel"
    MAIL = "mail.syslog"
    DNSMASQ = "dnsmasq.log"
    OPENVPN = "openvpn.log"
    APACHE_ACCESS = "apache.access"
    APACHE_ERROR = "apache.error"
    AUDITD = "auditd.log"
    SURICATA_EVE = "suricata.eve"
    EXIM_MAIN = "exim.main"


@dataclass(frozen=True, slots=True)
class TelemetryEvent:
    """One normalised log event, ready to index."""

    event_id: str
    timestamp: datetime
    scenario_id: str
    dataset: EventDataset
    host: Host
    message: str
    provenance: Provenance
    fields: Mapping[str, FieldValue] = field(default_factory=dict, compare=False, hash=False)

    def __post_init__(self) -> None:
        """Validate ids, timestamp and field names against the ECS allowlist."""
        if not self.event_id.strip():
            raise InvariantViolationError("TelemetryEvent.event_id must be non-empty")
        object.__setattr__(
            self, "timestamp", ensure_utc(self.timestamp, field="TelemetryEvent.timestamp")
        )
        validate_scenario_name(self.scenario_id)
        unknown = sorted(set(self.fields) - set(ECS_FIELDS))
        if unknown:
            msg = f"fields not in the ECS allowlist: {unknown}"
            raise InvariantViolationError(msg)
        object.__setattr__(self, "fields", MappingProxyType(dict(self.fields)))
