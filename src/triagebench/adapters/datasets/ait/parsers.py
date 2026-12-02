"""Which parser handles which AIT-LDSv2 log file (paths relative to `gather/<host>/logs/`).

Verified against the russellmitchell file listing; see `docs/notes/dataset_formats.md`.
The first matching pattern wins. Bootstrap registers this table in the `ParserRegistry`.
"""

from __future__ import annotations

from triagebench.adapters.parsers.apache import ApacheAccessParser, ApacheErrorParser
from triagebench.adapters.parsers.auditd import AuditdParser
from triagebench.adapters.parsers.dated_text import EximMainlogParser, OpenVpnParser
from triagebench.adapters.parsers.suricata import SuricataEveParser
from triagebench.adapters.parsers.syslog import (
    AuthExtractor,
    DnsmasqExtractor,
    MailExtractor,
    SyslogParser,
)
from triagebench.domain.telemetry import EventDataset
from triagebench.ports.telemetry import LogParser


def ait_parser_table() -> tuple[tuple[str, LogParser], ...]:
    """Return `(glob pattern, parser)` pairs for AIT-LDSv2 logs, in match order."""
    access, error = ApacheAccessParser(), ApacheErrorParser()
    syslog = SyslogParser(EventDataset.SYSLOG)
    mail = SyslogParser(EventDataset.MAIL, [MailExtractor()])
    return (
        ("apache2/*access.log*", access),
        ("apache2/*error.log*", error),
        ("horde/*access*", access),
        ("horde/*error*", error),
        ("audit/audit.log*", AuditdParser()),
        ("suricata/eve.json*", SuricataEveParser()),
        ("auth.log*", SyslogParser(EventDataset.AUTH, [AuthExtractor()])),
        ("dnsmasq.log*", SyslogParser(EventDataset.DNSMASQ, [DnsmasqExtractor()])),
        ("kern.log*", SyslogParser(EventDataset.KERNEL)),
        ("mail.log*", mail),
        ("mail.info*", mail),
        ("mail.warn*", mail),
        ("mail.err*", mail),
        ("syslog*", syslog),
        ("messages*", syslog),
        ("user.log*", syslog),
        ("openvpn.log*", OpenVpnParser()),
        ("exim4/mainlog*", EximMainlogParser()),
    )
