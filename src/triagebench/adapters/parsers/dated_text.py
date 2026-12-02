"""Logs that start with `YYYY-MM-DD HH:MM:SS` in UTC: OpenVPN and Exim mainlog."""

from __future__ import annotations

import re
from datetime import UTC, datetime

from triagebench.adapters.parsers.common import put, put_ip, split_host_port
from triagebench.domain.telemetry import EventDataset, FieldValue
from triagebench.ports.telemetry import ParseContext, ParsedLine

_DATED = re.compile(r"^(?P<stamp>\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) (?P<message>.*)$")
_VPN_PEER = re.compile(r"^(?:(?P<user>[\w.@-]+)/)?(?P<peer>\[?[0-9a-fA-F.:]+\]?:\d+) (?P<rest>.*)$")


def _split(line: str) -> tuple[datetime, str] | None:
    match = _DATED.match(line)
    if match is None:
        return None
    stamp = datetime.strptime(match["stamp"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=UTC)
    return stamp, match["message"]


class OpenVpnParser:
    """OpenVPN server log; extracts the `user/ip:port` peer prefix when present."""

    @property
    def dataset(self) -> EventDataset:
        """The `event.dataset` this parser produces."""
        return EventDataset.OPENVPN

    def parse(self, line: str, context: ParseContext) -> ParsedLine | None:  # noqa: ARG002
        """Parse one OpenVPN line; None if it has no leading timestamp."""
        split = _split(line)
        if split is None:
            return None
        timestamp, message = split
        fields: dict[str, FieldValue] = {}
        if peer := _VPN_PEER.match(message):
            address, port = split_host_port(peer["peer"])
            put_ip(fields, "source.ip", address)
            put(fields, "source.port", port)
            put(fields, "user.name", peer["user"])
        return ParsedLine(timestamp=timestamp, message=message, fields=fields)


class EximMainlogParser:
    """Exim 4 `mainlog`."""

    @property
    def dataset(self) -> EventDataset:
        """The `event.dataset` this parser produces."""
        return EventDataset.EXIM_MAIN

    def parse(self, line: str, context: ParseContext) -> ParsedLine | None:  # noqa: ARG002
        """Parse one mainlog line; None if it has no leading timestamp."""
        split = _split(line)
        if split is None:
            return None
        timestamp, message = split
        return ParsedLine(timestamp=timestamp, message=message, fields={"process.name": "exim"})
