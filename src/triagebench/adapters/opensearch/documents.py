"""Conversion between domain objects and OpenSearch documents."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import Any, cast

from triagebench.domain.alert import Alert, SourceSystem
from triagebench.domain.entities import Host, IpAddress
from triagebench.domain.frozen import thaw
from triagebench.domain.provenance import Provenance
from triagebench.domain.telemetry import ECS_FIELDS, EventDataset, FieldValue, TelemetryEvent

# Any: OpenSearch documents are heterogeneous JSON; values are validated by the domain types.
type Document = dict[str, Any]


def nest(flat: Mapping[str, object]) -> Document:
    """Turn dotted keys into nested objects: `{"a.b": 1}` -> `{"a": {"b": 1}}`."""
    root: Document = {}
    for dotted, value in flat.items():
        node = root
        *parents, leaf = dotted.split(".")
        for part in parents:
            node = node.setdefault(part, {})
        node[leaf] = value
    return root


def flatten(document: Mapping[str, Any], prefix: str = "") -> dict[str, Any]:
    """Inverse of `nest` for objects; lists are kept as values."""
    flat: dict[str, Any] = {}
    for key, value in document.items():
        dotted = f"{prefix}{key}"
        if isinstance(value, Mapping):
            flat.update(flatten(value, f"{dotted}."))
        else:
            flat[dotted] = value
    return flat


def event_to_document(event: TelemetryEvent) -> Document:
    """Serialise a telemetry event."""
    flat: dict[str, object] = {
        "@timestamp": event.timestamp.isoformat(),
        "message": event.message,
        "event.id": event.event_id,
        "event.dataset": event.dataset.value,
        "event.sequence": event.provenance.line_number,
        "host.name": event.host.name,
        "log.file.path": event.provenance.file,
        "tb.scenario_id": event.scenario_id,
        "tb.source_dataset": event.provenance.dataset,
        "tb.source_version": event.provenance.dataset_version,
    }
    if event.host.ip is not None:
        flat["host.ip"] = event.host.ip.value
    flat.update(event.fields)
    return nest(flat)


def document_to_event(document: Mapping[str, Any]) -> TelemetryEvent:
    """Deserialise a telemetry event."""
    flat = flatten(document)
    host_ip = flat.get("host.ip")
    fields = {key: cast("FieldValue", flat[key]) for key in ECS_FIELDS if key in flat}
    return TelemetryEvent(
        event_id=str(flat["event.id"]),
        timestamp=datetime.fromisoformat(str(flat["@timestamp"])),
        scenario_id=str(flat["tb.scenario_id"]),
        dataset=EventDataset(str(flat["event.dataset"])),
        host=Host(str(flat["host.name"]), IpAddress(str(host_ip)) if host_ip else None),
        message=str(flat.get("message", "")),
        provenance=Provenance(
            dataset=str(flat["tb.source_dataset"]),
            dataset_version=str(flat["tb.source_version"]),
            file=str(flat["log.file.path"]),
            line_number=int(flat["event.sequence"]),
        ),
        fields=fields,
    )


def alert_to_document(alert: Alert) -> Document:
    """Serialise an alert; the raw payload goes into the non-indexed `raw` object."""
    flat: dict[str, object] = {
        "@timestamp": alert.timestamp.isoformat(),
        "alert.id": alert.id,
        "rule.id": alert.rule_id,
        "rule.description": alert.rule_description,
        "rule.groups": list(alert.rule_groups),
        "event.module": alert.source_system.value,
        "host.name": alert.host.name,
        "log.file.path": alert.provenance.file,
        "event.sequence": alert.provenance.line_number,
        "tb.scenario_id": alert.scenario_id,
        "tb.source_dataset": alert.provenance.dataset,
        "tb.source_version": alert.provenance.dataset_version,
    }
    if alert.severity_level is not None:
        flat["rule.level"] = alert.severity_level
    if alert.host.ip is not None:
        flat["host.ip"] = alert.host.ip.value
    document = nest(flat)
    document["raw"] = thaw(alert.raw)
    return document


def document_to_alert(document: Mapping[str, Any]) -> Alert:
    """Deserialise an alert."""
    raw = document.get("raw", {})
    flat = flatten({key: value for key, value in document.items() if key != "raw"})
    host_ip = flat.get("host.ip")
    level = flat.get("rule.level")
    return Alert(
        id=str(flat["alert.id"]),
        timestamp=datetime.fromisoformat(str(flat["@timestamp"])),
        rule_id=str(flat["rule.id"]),
        rule_description=str(flat["rule.description"]),
        rule_groups=tuple(str(group) for group in flat.get("rule.groups", [])),
        severity_level=int(level) if level is not None else None,
        host=Host(str(flat["host.name"]), IpAddress(str(host_ip)) if host_ip else None),
        scenario_id=str(flat["tb.scenario_id"]),
        source_system=SourceSystem(str(flat["event.module"])),
        provenance=Provenance(
            dataset=str(flat["tb.source_dataset"]),
            dataset_version=str(flat["tb.source_version"]),
            file=str(flat["log.file.path"]),
            line_number=int(flat["event.sequence"]),
        ),
        raw=cast("Mapping[str, object]", raw),
    )
