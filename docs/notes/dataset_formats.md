# Dataset formats, as observed

Observed on the downloaded files on 2026-12-02 (russellmitchell unless noted). Parsers were
written against these observations; unit tests use synthetic lines of the same shape
(ADR 0008).

## Scenario archive layout (AIT-LDSv2)

```
<scenario>/
  dataset.yaml            simulation metadata            never read (ADR 0009)
  environment/ rules/ labels/                             never read (ADR 0009)
  processing/config/servers.yaml   host inventory         read for host names, groups, IPs
  gather/<host>/logs/**   raw logs                        ingested (monitored hosts only)
```

`servers.yaml` maps an inventory key (for example `intranet_server`) to `hostname`, `groups`,
`default_ipv4_address` and more. The attacker is the `attacker` group (`attacker_0`). The
scenario catalogue uses the inventory key as the host name, because the same key names the
`gather/<key>/` directory. russellmitchell has 21 monitored hosts after dropping `attacker_0`.

## Log files and parsers (russellmitchell)

185 files are ingested. Paths are relative to `gather/<host>/logs/`; the first matching
pattern wins (`adapters/datasets/ait/parsers.py`).

| Pattern | Files | Size | Parser | Timestamp |
|---|---:|---:|---|---|
| `apache2/*access.log*` | 30 | 27.0 MB | Apache combined, optional `vhost:port` prefix | `[24/Jan/2022:07:34:57 +0000]` |
| `apache2/*error.log*` | 22 | 0.4 MB | Apache 2.4 error | `[Mon Jan 24 06:25:03.954255 2022]`, no zone, UTC |
| `horde/*access*`, `horde/*error*` | 6 | 13.4 MB | as Apache | as Apache |
| `audit/audit.log*` | 7 | 3.7 MB | auditd | `msg=audit(1642723741.072:375)`, epoch |
| `suricata/eve.json*` | 8 | 2,213 MB | Suricata EVE JSON | ISO 8601 with offset |
| `auth.log*` | 20 | 0.7 MB | syslog + sshd/PAM/su extractor | `Jan 23 06:25:05`, no year, UTC |
| `dnsmasq.log*` | 2 | 64.5 MB | syslog without host + DNS extractor | as syslog |
| `kern.log*`, `syslog*`, `messages*`, `user.log*` | 57 | 10.0 MB | syslog | as syslog |
| `mail.log*`, `mail.info*`, `mail.warn*`, `mail.err*` | 17 | 2.6 MB | syslog + dovecot extractor | as syslog |
| `openvpn.log*` | 1 | 0.5 MB | dated text + `user/ip:port` peer | `2022-01-21 00:09:11`, UTC |
| `exim4/mainlog*` | 15 | 1.3 MB | dated text | `2022-01-25 06:25:08`, UTC |

Example lines:

```
Jan 23 06:25:05 intranet-server CRON[22883]: pam_unix(cron:session): session closed for user root
Jan 20 11:21:42 dnsmasq[3326]: started, version 2.79 cachesize 150
type=USER_ACCT msg=audit(1642723741.072:375): pid=10125 uid=0 auid=4294967295 ... msg='op=PAM:accounting acct="root" exe="/usr/sbin/cron" ... res=success'
2022-01-21 00:09:11 jhall/192.168.230.165:46011 TLS: soft reset sec=3308/3308 bytes=45748/-1 pkts=649/0
10.143.2.91 - - [24/Jan/2022:07:34:57 +0000] "GET / HTTP/1.1" 200 6203 "-" "Mozilla/5.0 (X11; Ubuntu; Linux x86_64; rv:86.0) ..."
{"timestamp":"2022-01-20T13:16:53.709056+0000","flow_id":...,"event_type":"dns","src_ip":"192.168.230.4",...}
```

Notes:

- auditd `USER_*` records nest their key-value payload in `msg='...'`; the parser unwraps it.
- Suricata `stats` records (365,158 lines in russellmitchell) are skipped by design.
- About 4,750 Apache error-log lines have no `[date]` header (multi-line output from other
  programs). They are counted as `unparsed`, not dropped silently.
- rsyslog writes some messages to more than one file (for example `mail.log` and
  `mail.info`, `syslog` and `messages`). Both copies are ingested, as a SIEM collecting both
  files would. Event ids include the file path, so the copies are distinct documents.
- Lines are split on LF only, so line numbers match `wc -l` and the authors' numbering.
  A scan of russellmitchell found no stray CR characters inside lines.

Parse dry run, in-window events: apache.access 146,556; apache.error 149; auditd 18,740;
dnsmasq 503,498; exim 7,393; mail 19,352; openvpn 5,537; suricata.eve 677,159; auth 5,319;
kernel 841; syslog 45,254. Total about 1.43 million.

## Alerts (AIT-ADS)

`<scenario>_wazuh.json`: one Wazuh alert per line, including Suricata alerts relayed by Wazuh
(their `rule.description` starts with `Suricata: `). Fields used: `id` (unique), `@timestamp`
(for example `2022-01-21T00:02:27.000000Z`; equals the event time), `rule.id`,
`rule.description`, `rule.level`, `rule.groups`, `agent.ip`. The whole record is kept as
`raw` (stored, not indexed).

`<scenario>_aminer.json`: one AMiner record per line. Fields used:
`AnalysisComponent.{AnalysisComponentIdentifier, AnalysisComponentType,
AnalysisComponentName}`, `LogData.DetectionTimestamp` (list of epoch seconds; the last is
used), `AMiner.ID` (the host IP). Records have no id, so ids are synthesised as
`aminer-<scenario>-<line>` (ADR 0005).

Per-scenario counts (Wazuh / AMiner lines): russellmitchell 41,488 / 4,056; fox 462,523 /
10,581; harrison 583,754 / 10,194; santos 126,513 / 4,266; shaw 68,539 / 2,243; wardbeck
88,204 / 3,053; wheeler 603,939 / 12,222; wilson 625,303 / 8,943.

All 45,544 russellmitchell alerts resolve to one of the 21 inventory hosts by IP; none
resolve to an attacker host.
