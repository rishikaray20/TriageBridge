"""BSD syslog (RFC 3164 style) lines and program-specific field extractors.

Header: `Mon DD HH:MM:SS [host] program[pid]: message`. The host is optional (dnsmasq writes
its own log file without one). Year and zone are absent; see `infer_year`.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Protocol

from triagebench.adapters.parsers.common import infer_year, put, put_ip, to_int
from triagebench.domain.telemetry import EventDataset, FieldValue
from triagebench.ports.telemetry import ParseContext, ParsedLine

_MONTHS = {
    name: index
    for index, name in enumerate(
        ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"),
        start=1,
    )
}
_HEADER = re.compile(
    r"^(?P<month>[A-Z][a-z]{2}) +(?P<day>\d{1,2}) (?P<clock>\d{2}:\d{2}:\d{2}) "
    r"(?:(?P<host>[\w.-]+) )?(?P<program>[^\s\[\]:]+)(?:\[(?P<pid>\d+)\])?: ?(?P<message>.*)$"
)


class FieldExtractor(Protocol):
    """Adds program-specific fields from a syslog message."""

    def extract(self, program: str, message: str, fields: dict[str, FieldValue]) -> None:
        """Add fields to `fields` if `message` is recognised."""
        ...


class SyslogParser:
    """Parses syslog headers and applies optional extractors for known programs."""

    def __init__(self, dataset: EventDataset, extractors: Sequence[FieldExtractor] = ()) -> None:
        """Set the produced dataset and the extractors to apply in order."""
        self._dataset = dataset
        self._extractors = tuple(extractors)

    @property
    def dataset(self) -> EventDataset:
        """The `event.dataset` this parser produces."""
        return self._dataset

    def parse(self, line: str, context: ParseContext) -> ParsedLine | None:
        """Parse one syslog line; None if the header does not match."""
        match = _HEADER.match(line)
        if match is None:
            return None
        month = _MONTHS.get(match["month"])
        if month is None:
            return None
        timestamp = infer_year(month, int(match["day"]), match["clock"], context.scenario_window)
        if timestamp is None:
            return None
        program, message = match["program"], match["message"]
        fields: dict[str, FieldValue] = {"process.name": program}
        put(fields, "process.pid", to_int(match["pid"]))
        for extractor in self._extractors:
            extractor.extract(program, message, fields)
        return ParsedLine(timestamp=timestamp, message=message, fields=fields)


_SSH_LOGIN = re.compile(
    r"^(?P<outcome>Accepted|Failed) (?P<method>\S+) for (?:invalid user )?(?P<user>\S+) "
    r"from (?P<ip>\S+) port (?P<port>\d+)"
)
_SSH_NO_IDENT = re.compile(r"^Did not receive identification string from (?P<ip>\S+)")
_PAM_SESSION = re.compile(r"session (?P<action>opened|closed) for user (?P<user>[^\s(]+)")
_SU = re.compile(r"^(?:Successful|FAILED) su for (?P<target>\S+) by (?P<user>\S+)")


class AuthExtractor:
    """sshd logins, PAM sessions and su in `auth.log`."""

    def extract(self, program: str, message: str, fields: dict[str, FieldValue]) -> None:
        """Add user, source and outcome fields for recognised auth messages."""
        if program == "sshd":
            self._sshd(message, fields)
        if session := _PAM_SESSION.search(message):
            fields["event.action"] = f"session-{session['action']}"
            fields["user.name"] = session["user"]
        if su := _SU.match(message):
            fields["event.action"] = "su"
            fields["event.outcome"] = "success" if message.startswith("Successful") else "failure"
            fields["user.name"] = su["user"]
            fields["user.target.name"] = su["target"]

    @staticmethod
    def _sshd(message: str, fields: dict[str, FieldValue]) -> None:
        if login := _SSH_LOGIN.match(message):
            fields["event.action"] = f"ssh-login-{login['method']}"
            fields["event.outcome"] = "success" if login["outcome"] == "Accepted" else "failure"
            fields["user.name"] = login["user"]
            put_ip(fields, "source.ip", login["ip"])
            put(fields, "source.port", to_int(login["port"]))
        elif probe := _SSH_NO_IDENT.match(message):
            fields["event.action"] = "ssh-no-identification"
            put_ip(fields, "source.ip", probe["ip"])


_DNS_QUERY = re.compile(r"^query\[(?P<type>[A-Z0-9]+)\] (?P<name>\S+) from (?P<ip>\S+)$")
_DNS_REPLY = re.compile(r"^(?P<kind>reply|cached) (?P<name>\S+) is (?P<answer>\S+)$")
_DNS_FORWARD = re.compile(r"^forwarded (?P<name>\S+) to (?P<ip>\S+)$")


class DnsmasqExtractor:
    """dnsmasq query, reply and forward lines."""

    def extract(self, program: str, message: str, fields: dict[str, FieldValue]) -> None:
        """Add DNS question, client and answer fields."""
        if program != "dnsmasq":
            return
        if query := _DNS_QUERY.match(message):
            fields.update({"dns.type": "query", "dns.question.name": query["name"]})
            fields["dns.question.type"] = query["type"]
            put_ip(fields, "source.ip", query["ip"])
        elif reply := _DNS_REPLY.match(message):
            fields.update({"dns.type": "answer", "dns.question.name": reply["name"]})
            put_ip(fields, "dns.resolved_ip", reply["answer"])
        elif forward := _DNS_FORWARD.match(message):
            fields.update({"dns.type": "forward", "dns.question.name": forward["name"]})
            put_ip(fields, "destination.ip", forward["ip"])


_DOVECOT_LOGIN = re.compile(r"Login: user=<(?P<user>[^>]*)>.*?rip=(?P<ip>[0-9a-fA-F.:]+)")
_DOVECOT_FAIL = re.compile(r"(?:auth failed|Disconnected).*?user=<(?P<user>[^>]*)>")


class MailExtractor:
    """Dovecot logins and failures in `mail.log`."""

    def extract(self, program: str, message: str, fields: dict[str, FieldValue]) -> None:
        """Add user and client fields for dovecot login lines."""
        if not program.startswith("dovecot"):
            return
        if login := _DOVECOT_LOGIN.search(message):
            fields.update({"event.action": "imap-login", "event.outcome": "success"})
            fields["user.name"] = login["user"]
            put_ip(fields, "source.ip", login["ip"])
        elif failure := _DOVECOT_FAIL.search(message):
            fields["event.action"] = "imap-login"
            fields["event.outcome"] = "failure"
            put(fields, "user.name", failure["user"])
