"""Suricata EVE JSON (`eve.json`)."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import cast

from triagebench.adapters.parsers.common import put, put_ip, to_int
from triagebench.domain.telemetry import EventDataset, FieldValue
from triagebench.ports.telemetry import ParseContext, ParsedLine, SkippedLine

type Json = Mapping[str, object]

_SKIPPED_TYPES = frozenset({"stats"})


def _section(record: Json, key: str) -> Json:
    value = record.get(key)
    return cast("Json", value) if isinstance(value, Mapping) else {}


def _text(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


def _alert(record: Json, fields: dict[str, FieldValue]) -> None:
    alert = _section(record, "alert")
    put(fields, "rule.id", str(alert["signature_id"]) if "signature_id" in alert else None)
    put(fields, "rule.name", _text(alert.get("signature")))
    put(fields, "rule.category", _text(alert.get("category")))


def _dns(record: Json, fields: dict[str, FieldValue]) -> None:
    dns = _section(record, "dns")
    put(fields, "dns.type", _text(dns.get("type")))
    put(fields, "dns.question.name", _text(dns.get("rrname")))
    put(fields, "dns.question.type", _text(dns.get("rrtype")))
    put_ip(fields, "dns.resolved_ip", dns.get("rdata"))


def _http(record: Json, fields: dict[str, FieldValue]) -> None:
    http = _section(record, "http")
    put(fields, "url.domain", _text(http.get("hostname")))
    put(fields, "url.original", _text(http.get("url")))
    put(fields, "http.request.method", _text(http.get("http_method")))
    put(fields, "http.response.status_code", to_int(http.get("status")))
    put(fields, "http.response.body.bytes", to_int(http.get("length")))
    put(fields, "user_agent.original", _text(http.get("http_user_agent")))


def _tls(record: Json, fields: dict[str, FieldValue]) -> None:
    put(fields, "tls.client.server_name", _text(_section(record, "tls").get("sni")))


def _flow(record: Json, fields: dict[str, FieldValue]) -> None:
    flow = _section(record, "flow")
    put(fields, "source.bytes", to_int(flow.get("bytes_toserver")))
    put(fields, "destination.bytes", to_int(flow.get("bytes_toclient")))
    put(fields, "source.packets", to_int(flow.get("pkts_toserver")))
    put(fields, "destination.packets", to_int(flow.get("pkts_toclient")))


_SECTION_PARSERS: Mapping[str, Callable[[Json, dict[str, FieldValue]], None]] = {
    "alert": _alert,
    "dns": _dns,
    "http": _http,
    "fileinfo": _http,
    "tls": _tls,
    "flow": _flow,
}


class SuricataEveParser:
    """One EVE record per line; `stats` records are skipped by design."""

    @property
    def dataset(self) -> EventDataset:
        """The `event.dataset` this parser produces."""
        return EventDataset.SURICATA_EVE

    def parse(self, line: str, context: ParseContext) -> ParsedLine | SkippedLine | None:  # noqa: ARG002
        """Parse one EVE record; None if it is not valid JSON with a timestamp."""
        try:
            record = json.loads(line)
            timestamp = datetime.fromisoformat(str(record["timestamp"])).astimezone(UTC)
        except (ValueError, KeyError, TypeError):
            return None
        if not isinstance(record, Mapping):
            return None
        event_type = str(record.get("event_type", ""))
        if event_type in _SKIPPED_TYPES:
            return SkippedLine(reason=f"suricata {event_type} record")
        fields = _network_fields(record, event_type)
        handler = _SECTION_PARSERS.get(event_type)
        if handler is not None:
            handler(record, fields)
        return ParsedLine(timestamp=timestamp, message=_summary(fields), fields=fields)


def _network_fields(record: Json, event_type: str) -> dict[str, FieldValue]:
    fields: dict[str, FieldValue] = {"event.action": event_type or "unknown"}
    put_ip(fields, "source.ip", record.get("src_ip"))
    put(fields, "source.port", to_int(record.get("src_port")))
    put_ip(fields, "destination.ip", record.get("dest_ip"))
    put(fields, "destination.port", to_int(record.get("dest_port")))
    put(fields, "network.transport", _text(record.get("proto")))
    put(fields, "network.protocol", _text(record.get("app_proto")))
    put(fields, "network.community_id", _text(record.get("community_id")))
    return fields


def _summary(fields: Mapping[str, FieldValue]) -> str:
    source = f"{fields.get('source.ip', '?')}:{fields.get('source.port', '?')}"
    destination = f"{fields.get('destination.ip', '?')}:{fields.get('destination.port', '?')}"
    detail = next(
        (
            str(fields[key])
            for key in ("rule.name", "dns.question.name", "url.original", "tls.client.server_name")
            if key in fields
        ),
        "",
    )
    action = fields["event.action"]
    return (
        f"{action} {source} -> {destination} {fields.get('network.transport', '')} {detail}".strip()
    )
