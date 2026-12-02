"""Parsers on synthetic lines shaped like the documented formats (ADR 0008)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest

from tests.builders import WEB, WINDOW
from triagebench.adapters.parsers.apache import ApacheAccessParser, ApacheErrorParser
from triagebench.adapters.parsers.auditd import AuditdParser
from triagebench.adapters.parsers.common import infer_year, split_host_port, to_int
from triagebench.adapters.parsers.dated_text import EximMainlogParser, OpenVpnParser
from triagebench.adapters.parsers.suricata import SuricataEveParser
from triagebench.adapters.parsers.syslog import (
    AuthExtractor,
    DnsmasqExtractor,
    MailExtractor,
    SyslogParser,
)
from triagebench.domain.telemetry import EventDataset
from triagebench.domain.time import TimeWindow
from triagebench.ports.telemetry import ParseContext, ParsedLine, SkippedLine

pytestmark = pytest.mark.unit

CTX = ParseContext(host=WEB, scenario_window=WINDOW)


def parsed(result: ParsedLine | SkippedLine | None) -> ParsedLine:
    assert isinstance(result, ParsedLine)
    return result


class TestCommon:
    @pytest.mark.parametrize(
        ("value", "expected"),
        [("42", 42), (" -3 ", -3), (7, 7), (True, None), ("x", None), (None, None)],
    )
    def test_to_int(self, value: object, expected: int | None) -> None:
        assert to_int(value) == expected

    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            ("1.2.3.4:80", ("1.2.3.4", 80)),
            ("[::1]:443", ("::1", 443)),
            ("::1", ("::1", None)),
            ("h", ("h", None)),
        ],
    )
    def test_split_host_port(self, value: str, expected: tuple[str, int | None]) -> None:
        assert split_host_port(value) == expected

    def test_infer_year_prefers_the_window(self) -> None:
        assert infer_year(3, 1, "10:00:00", WINDOW) == datetime(2030, 3, 1, 10, tzinfo=UTC)

    def test_infer_year_across_new_year(self) -> None:
        window = TimeWindow(datetime(2030, 12, 31, tzinfo=UTC), datetime(2031, 1, 2, tzinfo=UTC))
        assert infer_year(1, 1, "01:00:00", window) == datetime(2031, 1, 1, 1, tzinfo=UTC)
        assert infer_year(12, 30, "23:00:00", window) == datetime(2030, 12, 30, 23, tzinfo=UTC)

    def test_infer_year_impossible_date(self) -> None:
        assert infer_year(2, 30, "00:00:00", WINDOW) is None


class TestSyslog:
    auth = SyslogParser(EventDataset.AUTH, [AuthExtractor()])

    def test_ssh_failure(self) -> None:
        line = "Mar  1 10:00:01 web-1 sshd[812]: Failed password for invalid user admin from 10.9.9.9 port 4242 ssh2"
        result = parsed(self.auth.parse(line, CTX))
        assert result.timestamp == datetime(2030, 3, 1, 10, 0, 1, tzinfo=UTC)
        assert result.fields == {
            "process.name": "sshd",
            "process.pid": 812,
            "event.action": "ssh-login-password",
            "event.outcome": "failure",
            "user.name": "admin",
            "source.ip": "10.9.9.9",
            "source.port": 4242,
        }

    def test_ssh_probe_pam_and_su(self) -> None:
        probe = parsed(
            self.auth.parse(
                "Mar  1 10:00:02 web-1 sshd[1]: Did not receive identification string from 10.9.9.9",
                CTX,
            )
        )
        assert probe.fields["event.action"] == "ssh-no-identification"
        pam = parsed(
            self.auth.parse(
                "Mar  1 10:00:03 web-1 CRON[5]: pam_unix(cron:session): session opened for user root by (uid=0)",
                CTX,
            )
        )
        assert (pam.fields["event.action"], pam.fields["user.name"]) == ("session-opened", "root")
        su = parsed(
            self.auth.parse("Mar  1 10:00:04 web-1 su[9]: Successful su for root by alice", CTX)
        )
        assert (su.fields["user.target.name"], su.fields["event.outcome"]) == ("root", "success")

    @pytest.mark.parametrize("line", ["garbage", "Foo  1 10:00:00 web-1 x: y", ""])
    def test_unparseable(self, line: str) -> None:
        assert self.auth.parse(line, CTX) is None

    def test_dnsmasq_without_host(self) -> None:
        parser = SyslogParser(EventDataset.DNSMASQ, [DnsmasqExtractor()])
        query = parsed(
            parser.parse("Mar  1 10:00:00 dnsmasq[77]: query[A] evil.example from 10.0.0.10", CTX)
        )
        assert query.fields["dns.question.name"] == "evil.example"
        assert query.fields["source.ip"] == "10.0.0.10"
        reply = parsed(
            parser.parse("Mar  1 10:00:00 dnsmasq[77]: reply evil.example is 192.0.2.1", CTX)
        )
        assert reply.fields["dns.resolved_ip"] == "192.0.2.1"
        forward = parsed(
            parser.parse("Mar  1 10:00:00 dnsmasq[77]: forwarded evil.example to 192.0.2.53", CTX)
        )
        assert forward.fields["destination.ip"] == "192.0.2.53"
        other = parsed(parser.parse("Mar  1 10:00:00 web-1 cron[1]: nothing", CTX))
        assert "dns.type" not in other.fields

    def test_dovecot(self) -> None:
        parser = SyslogParser(EventDataset.MAIL, [MailExtractor()])
        ok = parsed(
            parser.parse(
                "Mar  1 10:00:00 mail dovecot: imap-login: Login: user=<bob>, method=PLAIN, rip=10.0.0.9, lip=10.0.0.2",
                CTX,
            )
        )
        assert (ok.fields["user.name"], ok.fields["source.ip"]) == ("bob", "10.0.0.9")
        bad = parsed(
            parser.parse(
                "Mar  1 10:00:00 mail dovecot: auth failed, 1 attempts in 2 secs: user=<eve>", CTX
            )
        )
        assert bad.fields["event.outcome"] == "failure"


class TestApache:
    def test_combined_with_vhost(self) -> None:
        line = (
            'intranet.example:80 10.9.9.9 - - [01/Mar/2030:12:00:00 +0100] "GET /wp-login.php?x=1 HTTP/1.1" '
            '404 512 "-" "curl/8.0"'
        )
        result = parsed(ApacheAccessParser().parse(line, CTX))
        assert result.timestamp == datetime(2030, 3, 1, 11, tzinfo=UTC)
        assert result.fields["url.domain"] == "intranet.example"
        assert result.fields["http.request.method"] == "GET"
        assert result.fields["http.response.status_code"] == 404
        assert result.fields["user_agent.original"] == "curl/8.0"
        assert "http.request.referrer" not in result.fields

    def test_malformed_request_and_dash_size(self) -> None:
        line = '10.9.9.9 - bob [01/Mar/2030:12:00:00 +0000] "\\x16\\x03" 400 -'
        result = parsed(ApacheAccessParser().parse(line, CTX))
        assert result.fields["url.original"] == "\\x16\\x03"
        assert result.fields["user.name"] == "bob"
        assert "http.response.body.bytes" not in result.fields

    def test_access_rejects_bad_lines(self) -> None:
        assert ApacheAccessParser().parse("nonsense", CTX) is None
        bad_date = '1.2.3.4 - - [99/Foo/2030:12:00:00 +0000] "GET / HTTP/1.1" 200 1'
        assert ApacheAccessParser().parse(bad_date, CTX) is None

    def test_error_log(self) -> None:
        line = "[Fri Mar 01 10:00:00.123456 2030] [php7:error] [pid 42] [client 10.9.9.9:5555] AH01071: Got error"
        result = parsed(ApacheErrorParser().parse(line, CTX))
        assert result.timestamp == datetime(2030, 3, 1, 10, 0, 0, 123456, tzinfo=UTC)
        assert result.fields["log.level"] == "error"
        assert result.fields["source.port"] == 5555
        assert result.fields["error.code"] == "AH01071"
        plain = parsed(
            ApacheErrorParser().parse("[Fri Mar 01 10:00:00 2030] [:notice] [pid 1] ready", CTX)
        )
        assert "process.name" not in plain.fields
        assert ApacheErrorParser().parse("  continuation", CTX) is None


class TestAuditd:
    def test_user_login(self) -> None:
        line = (
            "type=USER_LOGIN msg=audit(1898503200.123:99): pid=5 uid=0 auid=4294967295 "
            'msg=\'op=login acct="alice" exe="/usr/sbin/sshd" addr=10.9.9.9 res=failed\''
        )
        result = parsed(AuditdParser().parse(line, CTX))
        assert result.fields["event.action"] == "user_login"
        assert result.fields["user.name"] == "alice"
        assert result.fields["event.outcome"] == "failure"
        assert result.fields["source.ip"] == "10.9.9.9"
        assert result.timestamp == datetime.fromtimestamp(1898503200.123, UTC)

    def test_nested_msg_payload_is_unwrapped(self) -> None:
        line = "type=USER_AUTH msg=audit(1898503200:7): pid=5 uid=0 msg='op=PAM:authentication acct=\"bob\" res=success'"
        result = parsed(AuditdParser().parse(line, CTX))
        assert result.fields["event.outcome"] == "success"
        assert result.fields["user.name"] == "bob"

    def test_syscall_success_and_unset_uid(self) -> None:
        line = 'type=SYSCALL msg=audit(1898503200:1): success=yes pid=7 uid=4294967295 comm="nc" exe="/bin/nc"'
        result = parsed(AuditdParser().parse(line, CTX))
        assert result.fields["event.outcome"] == "success"
        assert "user.id" not in result.fields
        assert AuditdParser().parse("type=X something", CTX) is None


class TestSuricata:
    def line(self, **record: object) -> str:
        base: dict[str, object] = {
            "timestamp": "2030-03-01T10:00:00.000000+0000",
            "src_ip": "10.9.9.9",
            "src_port": 1,
            "dest_ip": "10.0.0.10",
            "dest_port": 80,
            "proto": "TCP",
        }
        return json.dumps(base | record)

    def test_alert(self) -> None:
        line = self.line(
            event_type="alert",
            alert={"signature_id": 2001, "signature": "ET SCAN", "category": "recon"},
        )
        result = parsed(SuricataEveParser().parse(line, CTX))
        assert result.fields["rule.id"] == "2001"
        assert result.message == "alert 10.9.9.9:1 -> 10.0.0.10:80 TCP ET SCAN"

    @pytest.mark.parametrize(
        ("event_type", "section", "field", "value"),
        [
            (
                "dns",
                {"type": "query", "rrname": "x.example", "rrtype": "A"},
                "dns.question.name",
                "x.example",
            ),
            (
                "http",
                {"hostname": "h", "url": "/a", "status": 200},
                "http.response.status_code",
                200,
            ),
            ("tls", {"sni": "s.example"}, "tls.client.server_name", "s.example"),
            ("flow", {"bytes_toserver": 10}, "source.bytes", 10),
        ],
    )
    def test_sections(
        self, event_type: str, section: dict[str, object], field: str, value: object
    ) -> None:
        result = parsed(
            SuricataEveParser().parse(
                self.line(event_type=event_type, **{event_type: section}), CTX
            )
        )
        assert result.fields[field] == value

    def test_stats_skipped_and_garbage_rejected(self) -> None:
        assert isinstance(
            SuricataEveParser().parse(self.line(event_type="stats"), CTX), SkippedLine
        )
        assert SuricataEveParser().parse("{not json", CTX) is None
        assert SuricataEveParser().parse('{"no": "timestamp"}', CTX) is None
        unknown = parsed(
            SuricataEveParser().parse(self.line(event_type="anomaly", alert="not a dict"), CTX)
        )
        assert unknown.fields["event.action"] == "anomaly"


class TestDatedText:
    def test_openvpn_peer(self) -> None:
        result = parsed(
            OpenVpnParser().parse("2030-03-01 10:00:00 alice/10.9.9.9:1194 MULTI: Learn", CTX)
        )
        assert (result.fields["user.name"], result.fields["source.port"]) == ("alice", 1194)
        bare = parsed(
            OpenVpnParser().parse("2030-03-01 10:00:00 Initialization Sequence Completed", CTX)
        )
        assert bare.fields == {}
        assert OpenVpnParser().parse("no date", CTX) is None

    def test_exim(self) -> None:
        result = parsed(EximMainlogParser().parse("2030-03-01 10:00:00 1abc-000 <= a@b H=x", CTX))
        assert result.timestamp - datetime(2030, 3, 1, 10, tzinfo=UTC) == timedelta(0)
        assert EximMainlogParser().parse("bad", CTX) is None
