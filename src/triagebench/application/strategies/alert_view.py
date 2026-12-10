"""What the model sees of an alert: normalised fields plus a safe subset of raw fields.

Never shown: the alert id and provenance (AMiner ids and file names contain the scenario
name), the scenario id, and every raw field outside `SAFE_RAW_FIELDS`, in particular
`data.alert.metadata.*` and anything label-like (ADR 0009). The allowlist was chosen from
the raw keys observed in the dev scenarios (docs/notes/rule_groups.md).
"""

from __future__ import annotations

from collections.abc import Mapping

from triagebench.application.strategies.untrusted import FIELD_TOKENS, neutralize
from triagebench.domain.alert import Alert

SAFE_RAW_FIELDS: tuple[str, ...] = (
    "location",
    "decoder.name",
    "predecoder.program_name",
    "full_log",
    "data.srcip",
    "data.srcport",
    "data.dstip",
    "data.dstport",
    "data.srcuser",
    "data.dstuser",
    "data.protocol",
    "data.url",
    "data.id",
    "data.command",
    "data.tty",
    "data.src_ip",
    "data.src_port",
    "data.dest_ip",
    "data.dest_port",
    "data.proto",
    "data.app_proto",
    "data.event_type",
    "data.alert.signature",
    "data.alert.signature_id",
    "data.alert.category",
    "data.alert.severity",
    "data.alert.action",
    "data.dns.query",
    "data.tls.sni",
    "data.audit.type",
    "data.audit.exe",
    "data.audit.command",
    "data.audit.uid",
    "data.audit.auid",
    "rule.firedtimes",
    "rule.mitre.technique",
)
"""Dotted raw paths that may be shown, in display order."""

FORBIDDEN_FRAGMENTS = ("metadata", "label", "ground_truth", "is_attack", "verdict", "phase")
MAX_VALUE_CHARS = 400


def _lookup(raw: Mapping[str, object], path: str) -> object | None:
    node: object = raw
    for part in path.split("."):
        if not isinstance(node, Mapping) or part not in node:
            return None
        node = node[part]
    return node


def _text(value: object) -> str:
    items = value if isinstance(value, tuple | list) else (value,)
    text = " ".join(neutralize(", ".join(str(item) for item in items), FIELD_TOKENS).split())
    return text if len(text) <= MAX_VALUE_CHARS else text[: MAX_VALUE_CHARS - 3] + "..."


def safe_raw_fields(alert: Alert) -> tuple[tuple[str, str], ...]:
    """`(path, value)` pairs of the allowlisted raw fields that are present and scalar-like."""
    pairs: list[tuple[str, str]] = []
    for path in SAFE_RAW_FIELDS:
        if any(fragment in path for fragment in FORBIDDEN_FRAGMENTS):
            continue
        value = _lookup(alert.raw, path)
        if value is None or isinstance(value, Mapping):
            continue
        text = _text(value)
        if text:
            pairs.append((path, text))
    return tuple(pairs)


def alert_variables(alert: Alert) -> dict[str, object]:
    """Template variables describing the alert (no ids, scenario or provenance)."""
    return {
        "rule_id": alert.rule_id,
        "description": _text(alert.rule_description),
        "level": "unknown" if alert.severity_level is None else str(alert.severity_level),
        "groups": _text(", ".join(alert.rule_groups)) or "none",
        "host": _text(alert.host.name),
        "host_ip": str(alert.host.ip) if alert.host.ip else "unknown",
        "time": alert.timestamp.isoformat(),
        "source_system": str(alert.source_system),
        "raw_fields": [{"name": name, "value": value} for name, value in safe_raw_fields(alert)],
    }
