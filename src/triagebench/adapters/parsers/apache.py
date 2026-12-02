"""Apache HTTP Server access (combined, optionally vhost-prefixed) and error logs."""

from __future__ import annotations

import re
from datetime import UTC, datetime

from triagebench.adapters.parsers.common import put, put_ip, split_host_port, to_int
from triagebench.domain.telemetry import EventDataset, FieldValue
from triagebench.ports.telemetry import ParseContext, ParsedLine

_ACCESS = re.compile(
    r"^(?:(?P<vhost>[\w.-]+:\d+) )?(?P<client>\S+) \S+ (?P<user>\S+) \[(?P<time>[^\]]+)\] "
    r'"(?P<request>(?:[^"\\]|\\.)*)" (?P<status>\d{3}) (?P<size>\d+|-)'
    r'(?: "(?P<referrer>(?:[^"\\]|\\.)*)" "(?P<agent>(?:[^"\\]|\\.)*)")?'
)
_REQUEST = re.compile(r"^(?P<method>[A-Z]+) (?P<url>\S+)(?: HTTP/(?P<version>[\d.]+))?$")


class ApacheAccessParser:
    """Common/combined log format, with or without a leading `vhost:port`."""

    @property
    def dataset(self) -> EventDataset:
        """The `event.dataset` this parser produces."""
        return EventDataset.APACHE_ACCESS

    def parse(self, line: str, context: ParseContext) -> ParsedLine | None:  # noqa: ARG002
        """Parse one access-log line; None if it does not match the format."""
        match = _ACCESS.match(line)
        if match is None:
            return None
        try:
            timestamp = datetime.strptime(match["time"], "%d/%b/%Y:%H:%M:%S %z")
        except ValueError:
            return None
        fields: dict[str, FieldValue] = {}
        put_ip(fields, "source.ip", match["client"])
        put(fields, "user.name", None if match["user"] == "-" else match["user"])
        put(fields, "http.response.status_code", to_int(match["status"]))
        put(fields, "http.response.body.bytes", to_int(match["size"]))
        put(fields, "http.request.referrer", _dash_to_none(match["referrer"]))
        put(fields, "user_agent.original", _dash_to_none(match["agent"]))
        if match["vhost"]:
            put(fields, "url.domain", match["vhost"].rsplit(":", 1)[0])
        _request_fields(match["request"], fields)
        return ParsedLine(timestamp=timestamp.astimezone(UTC), message=line, fields=fields)


def _request_fields(request: str, fields: dict[str, FieldValue]) -> None:
    parsed = _REQUEST.match(request)
    if parsed is None:
        put(fields, "url.original", _dash_to_none(request))
        return
    fields["http.request.method"] = parsed["method"]
    fields["url.original"] = parsed["url"]
    put(fields, "http.version", parsed["version"])


def _dash_to_none(value: str | None) -> str | None:
    return None if value in {None, "", "-"} else value


_ERROR = re.compile(
    r"^\[(?P<time>[A-Z][a-z]{2} [A-Z][a-z]{2} \d{2} \d{2}:\d{2}:\d{2}(?:\.\d+)? \d{4})\] "
    r"\[(?P<module>[^\]]*)\] \[pid (?P<pid>\d+)(?::tid \d+)?\]"
    r"(?: \[client (?P<client>[^\]]+)\])? (?P<message>.*)$"
)
_ERROR_CODE = re.compile(r"^(?P<code>AH\d{5}): ")


class ApacheErrorParser:
    """Apache 2.4 error log; times have no zone and are UTC (ADR 0010)."""

    @property
    def dataset(self) -> EventDataset:
        """The `event.dataset` this parser produces."""
        return EventDataset.APACHE_ERROR

    def parse(self, line: str, context: ParseContext) -> ParsedLine | None:  # noqa: ARG002
        """Parse one error-log line; None for continuation lines without a header."""
        match = _ERROR.match(line)
        if match is None:
            return None
        clock = match["time"]
        pattern = "%a %b %d %H:%M:%S.%f %Y" if "." in clock else "%a %b %d %H:%M:%S %Y"
        timestamp = datetime.strptime(clock, pattern).replace(tzinfo=UTC)
        message = match["message"]
        fields: dict[str, FieldValue] = {}
        module, _, level = match["module"].rpartition(":")
        put(fields, "log.level", level)
        put(fields, "process.name", module or None)
        put(fields, "process.pid", to_int(match["pid"]))
        if match["client"]:
            address, port = split_host_port(match["client"])
            put_ip(fields, "source.ip", address)
            put(fields, "source.port", port)
        if code := _ERROR_CODE.match(message):
            fields["error.code"] = code["code"]
        return ParsedLine(timestamp=timestamp, message=message, fields=fields)
