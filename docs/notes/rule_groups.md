# Rule groups in the dev scenarios (for `config/checklists.yaml`)

Verified 2026-12-03, read-only, against the lab's OpenSearch. Only the dev scenarios were
queried (`alerts-russellmitchell,alerts-fox,alerts-harrison,alerts-santos`); the test
scenarios were not looked at. No labels were read: the checklist is derived from rule
groups, rule descriptions, decoders and log locations only.

Field: `rule.groups` (keyword, `adapters/opensearch/mappings.py`). Query:

```
POST alerts-russellmitchell,alerts-fox,alerts-harrison,alerts-santos/_search?size=0
{"track_total_hits": true, "aggs": {"g": {"terms": {"field": "rule.groups", "size": 200},
  "aggs": {"r": {"terms": {"field": "rule.id", "size": 30}}, "idx": {"terms": {"field": "_index"}}}}}}
```

1,214,278 alerts in total (an alert has several groups, so counts overlap).

| Group | Alerts | Rule ids (description) |
|---|---:|---|
| web | 841,675 | 31101 (Web server 400 error code), 31151, 30305, 31516, 31104, 30306, 31509, 31122 |
| accesslog | 839,241 | 31101, 31151, 31104, 31122 |
| attack | 780,272 | 31101, 31516 (Suspicious URL access), 31104 (Common web attack), 31509 (CMS login attempt) |
| ids | 263,559 | 86601 (Suricata alert), 20101 (IDS event), 20152, 20162, 20151, 20100, 20161 |
| suricata | 131,766 | 86601 |
| dovecot | 104,664 | 9701 (auth success), 9705 (invalid user), 9751 (brute force) |
| authentication_success | 104,234 | 9701, 5501 (PAM session opened), 5715 (sshd auth success), 5304 (su) |
| recon | 60,029 | 31151 (multiple 400s from same source), 5706 (sshd insecure connection) |
| web_scan | 60,005 | 31151 |
| clamd, freshclam, virus | 3,684 each | 52507 (ClamAV database update) |
| access_denied, apache | 1,351 each | 30305, 30306 (Apache forbidden file / directory index) |
| appsec | 1,083 | 31516, 31509 |
| authentication_failed | 958 | 9705, 5503 (PAM login failed), 2501 (syslog auth failure) |
| syslog | 640 | 5503, 2501, 5501, 5502, 5706, 5551, 5715, 5402, 5403, 5304 |
| invalid_login | 486 | 9705 |
| pam | 390 | 5503, 5501, 5502, 5551 |
| fts | 261 | 20100 (first time this IDS alert is generated) |
| access_control | 190 | 2501 |
| audit, audit_selinux | 56 each | 80730 (Auditd SELinux permission check) |
| system_error | 47 | 31122 (Web server 500) |
| sshd | 40 | 5706, 5715 |
| authentication_failures | 35 | 5551, 9751 |
| sudo | 16 | 5402, 5403 |
| su | 4 | 5304 |

## Log locations per rule (sample of up to 200 alerts per rule, `raw.location`, `raw.decoder.name`)

| Rules | Location | Telemetry dataset |
|---|---|---|
| 31101, 31122, 31509, 31516 (web-accesslog) | `/var/log/apache2/*access*.log` | `apache.access` |
| 30305, 30306 (apache-errorlog) | `/var/log/apache2/intranet-error.log` | `apache.error` |
| 86601 | `/var/log/suricata/eve.json` | `suricata.eve` |
| 20100, 20101 (snort decoder) | `/var/log/suricata/fast.log` (not ingested, ADR 0009; same alerts are in eve.json) | `suricata.eve` |
| 9701, 9705, 9751 (dovecot) | `/var/log/mail.log`, `mail.info`, `syslog` | `mail.syslog` (also `system.syslog`) |
| 5501-5503, 5551, 5706, 5715, 5402, 5403, 5304 | `/var/log/auth.log` | `system.auth` |
| 2501 | `/var/log/user.log`, `/var/log/syslog` | `system.syslog` |
| 52507 (freshclam) | `/var/log/syslog` | `system.syslog` |
| 80730 (auditd) | `/var/log/audit/audit.log` | `auditd.log` |

The dataset names come from `adapters/datasets/ait/parsers.py` (glob table) and the
`event.dataset` terms of `telemetry-russellmitchell` (apache.access, apache.error,
suricata.eve, mail.syslog, system.auth, system.syslog, auditd.log, ...).

## Raw alert fields (for the prompt allowlist)

Flattened `raw` keys over 50 random alerts per rule id (29 rules): `location`,
`decoder.*`, `predecoder.*`, `full_log`, `previous_output`, `data.*` (srcip, srcport, dstip,
dstuser, srcuser, url, protocol, id, command, pwd, tty, uid, euid; Suricata: src_ip,
src_port, dest_ip, dest_port, proto, app_proto, event_type, flow.*, tls.*, dns.query,
alert.{signature, signature_id, category, severity, action, gid, rev},
**alert.metadata.\*** (excluded), metadata.flowints.*), `data.audit.*`, `rule.*`
(including compliance tags and `mitre.*`), `agent.*`, `manager.name`, `id`, `GeoLocation.*`,
`input.type`, `@timestamp`. The allowlist shown to agents is `SAFE_RAW_FIELDS` in
`application/strategies/alert_view.py`. Host names in the dev indices are role names
(`intranet_server`, `inet-firewall`, `mail`, `vpn`, `<name>_mail`, ...), not scenario names.
