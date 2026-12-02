"""Index names and strict mappings (ADR 0009).

Telemetry mappings are generated from `ECS_FIELDS`, so the domain allowlist is the single
source of truth. `dynamic: strict` rejects any document carrying an unmapped field, which is
the first line of defence against label leakage.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from triagebench.domain.telemetry import ECS_FIELDS

TELEMETRY_PREFIX = "telemetry-"
ALERTS_PREFIX = "alerts-"
_KEYWORD_LIMIT = 4096

# Any: request bodies for the OpenSearch API are heterogeneous JSON.
type Body = dict[str, Any]

# Fields every telemetry document has, besides the ECS allowlist.
TELEMETRY_CORE_FIELDS: Mapping[str, str] = {
    "@timestamp": "date",
    "message": "text",
    "event.id": "keyword",
    "event.dataset": "keyword",
    "event.sequence": "long",
    "host.name": "keyword",
    "host.ip": "ip",
    "log.file.path": "keyword",
    "tb.scenario_id": "keyword",
    "tb.source_dataset": "keyword",
    "tb.source_version": "keyword",
}

ALERT_FIELDS: Mapping[str, str] = {
    "@timestamp": "date",
    "alert.id": "keyword",
    "rule.id": "keyword",
    "rule.description": "text",
    "rule.groups": "keyword",
    "rule.level": "long",
    "event.module": "keyword",
    "host.name": "keyword",
    "host.ip": "ip",
    "log.file.path": "keyword",
    "event.sequence": "long",
    "tb.scenario_id": "keyword",
    "tb.source_dataset": "keyword",
    "tb.source_version": "keyword",
}


@dataclass(frozen=True, slots=True)
class IndexNames:
    """Index naming, with an optional prefix that isolates test runs."""

    prefix: str = ""

    def telemetry(self, scenario: str) -> str:
        """Telemetry index of a scenario."""
        return f"{self.prefix}{TELEMETRY_PREFIX}{scenario}"

    def alerts(self, scenario: str) -> str:
        """Alert index of a scenario."""
        return f"{self.prefix}{ALERTS_PREFIX}{scenario}"

    @property
    def telemetry_pattern(self) -> str:
        """Pattern matching every telemetry index."""
        return f"{self.prefix}{TELEMETRY_PREFIX}*"

    @property
    def alerts_pattern(self) -> str:
        """Pattern matching every alert index."""
        return f"{self.prefix}{ALERTS_PREFIX}*"


def _leaf(field_type: str) -> Body:
    if field_type == "keyword":
        return {"type": "keyword", "ignore_above": _KEYWORD_LIMIT}
    if field_type == "text":
        return {"type": "text", "fields": {"raw": {"type": "keyword", "ignore_above": 1024}}}
    return {"type": field_type}


def nested_properties(flat: Mapping[str, str]) -> Body:
    """Turn `{"a.b": "keyword"}` into OpenSearch `properties` with object nesting."""
    root: Body = {}
    for dotted, field_type in sorted(flat.items()):
        node = root
        *parents, leaf = dotted.split(".")
        for part in parents:
            node = node.setdefault(part, {"properties": {}})["properties"]
        node[leaf] = _leaf(field_type)
    return root


def telemetry_flat_fields() -> dict[str, str]:
    """All telemetry fields and their storage types."""
    flat = dict(TELEMETRY_CORE_FIELDS)
    flat.update({name: field_type.value for name, field_type in ECS_FIELDS.items()})
    return flat


def telemetry_template(pattern: str) -> Body:
    """Index template for telemetry indices."""
    return {
        "index_patterns": [pattern],
        "template": {
            "settings": {"number_of_shards": 1, "number_of_replicas": 0},
            "mappings": {
                "dynamic": "strict",
                "properties": nested_properties(telemetry_flat_fields()),
            },
        },
    }


def alerts_template(pattern: str) -> Body:
    """Index template for alert indices; the raw alert is stored but not indexed."""
    properties = nested_properties(ALERT_FIELDS)
    properties["raw"] = {"type": "object", "enabled": False}
    return {
        "index_patterns": [pattern],
        "template": {
            "settings": {"number_of_shards": 1, "number_of_replicas": 0},
            "mappings": {"dynamic": "strict", "properties": properties},
        },
    }
