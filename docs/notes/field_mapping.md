# Field mapping and time handling

## Normalised telemetry fields

Telemetry is normalised to a fixed allowlist of ECS-style fields (`domain/telemetry.py`,
`ECS_FIELDS`). The OpenSearch mapping is generated from the same list, with
`dynamic: strict`, so a field that is not on the list cannot reach the index.

Every document also has these core fields: `@timestamp`, `message`, `event.id`,
`event.dataset`, `event.sequence` (line number), `host.name`, `host.ip`, `log.file.path`,
`tb.scenario_id`, `tb.source_dataset`, `tb.source_version`.

| Source | Fields extracted |
|---|---|
| sshd (auth.log) | `event.action` (`ssh-login-<method>`, `ssh-no-identification`), `event.outcome`, `user.name`, `source.ip`, `source.port` |
| PAM, su (auth.log) | `event.action` (`session-opened/closed`, `su`), `event.outcome`, `user.name`, `user.target.name` |
| dnsmasq | `dns.type`, `dns.question.name`, `dns.question.type`, `dns.resolved_ip`, `source.ip`, `destination.ip` |
| dovecot (mail.log) | `event.action` (`imap-login`), `event.outcome`, `user.name`, `source.ip` |
| any syslog | `process.name`, `process.pid` |
| Apache access | `source.ip`, `user.name`, `http.request.method`, `url.original`, `url.domain` (vhost), `http.version`, `http.response.status_code`, `http.response.body.bytes`, `http.request.referrer`, `user_agent.original` |
| Apache error | `log.level`, `process.name` (module), `process.pid`, `source.ip`, `source.port`, `error.code` (`AHnnnnn`) |
| auditd | `event.action` (record type, lower case), `event.outcome`, `process.pid`, `process.executable`, `process.name`, `user.id`, `user.name`, `source.ip` |
| Suricata EVE | `event.action` (event type), `source.*`, `destination.*`, `network.transport`, `network.protocol`, `network.community_id`; per type: `rule.id/name/category` (alert), `dns.*`, `url.*`, `http.*`, `user_agent.original`, `tls.client.server_name`, byte and packet counts (flow) |
| OpenVPN | `user.name`, `source.ip`, `source.port` (from the `user/ip:port` prefix) |
| Exim | `process.name` |

IP fields are only set when the value is a valid IPv4 or IPv6 address, and are canonicalised.

## Time handling (ADR 0010)

All timestamps are stored in UTC.

- Formats with an explicit offset (Apache access, Suricata, Wazuh `@timestamp`) are
  converted to UTC.
- Formats without a zone (syslog, Apache error, OpenVPN, Exim) are taken as UTC. Evidence
  that the testbed hosts log in UTC: in `russellmitchell_wazuh.json`, 24,582 alerts carry the
  original log-line time in `predecoder.timestamp` (syslog `Jan 21 00:02:27` or Suricata
  `01/21/2022-00:14:21.351932` style), and for all 24,582 it equals the alert's
  `@timestamp`, which is UTC (`...Z`). The other 16,906 alerts have no predecoder time.
- Syslog has no year. `infer_year` picks the year that puts the event inside the scenario
  window, or, failing that, closest to it, which handles windows that cross New Year.
- Epoch-based formats (auditd, AMiner) are converted with `datetime.fromtimestamp(..., UTC)`.
- Events outside the scenario window are counted (`out_of_window`) and not indexed. Log files
  rotate across the window boundary, so this is expected.

## Alerts

Alert documents use `alert.id`, `@timestamp`, `rule.id`, `rule.description`, `rule.groups`,
`rule.level`, `event.module` (`wazuh`, `suricata` or `aminer`), `host.name`, `host.ip`,
`log.file.path` and `event.sequence` (provenance), the `tb.*` fields, and `raw` (the original
record, stored but not indexed).

## Authentication-bearing sources (Phase 2, `logon_timeline`)

Verified on `telemetry-russellmitchell` on 2026-12-03 (terms aggregation of `event.action`
per `event.dataset`, and a `value_count` of `user.name`):

| Source | Authentication events | `user.name` set |
|---|---|---|
| `system.auth` | `session-opened` 2,623, `session-closed` 2,619, `ssh-no-identification` 10, `ssh-login-publickey` 6, `su` 1 | 5,249 of 5,319 |
| `openvpn.log` | no `event.action`; every line is a VPN peer `user/ip:port` | 4,283 of 5,537 |
| `mail.syslog` | `imap-login` 9,728 (dovecot) | 9,688 of 19,352 |
| `auditd.log` | `user_auth` 2,566, `user_login` 6 (also `login`, `user_acct`, `cred_*`, `user_start/end`) | 0 (the parser does not set `user.name` for auditd here) |

`logon_timeline` therefore searches `system.auth`, `openvpn.log`, `mail.syslog` and
`auditd.log`, keeping events that match any of: `event.dataset` = `system.auth` or
`openvpn.log`, or `event.action` = `imap-login`, `user_auth` or `user_login`. A user filter
uses `user.name`, so auditd records only appear in host timelines. Most `system.auth`
events are cron PAM sessions of `root`.

## Process lineage (Phase 2, `process_tree`)

The allowlist has `process.name`, `process.pid` and `process.executable` but no parent
process field (`process.parent.*`, `ppid`), and no parser extracts one (auditd `SYSCALL`
records carry `ppid` in the raw text, but only 24 such records exist in russellmitchell and
the field is not extracted). `process_tree` therefore returns UNSUPPORTED with that reason.

## Asset roles (Phase 2, `enrich_entity`)

`config/assets.yaml` maps inventory keys (the SIEM's `host.name`) to a role and a zone. It
was derived on 2026-12-03 from `processing/config/servers.yaml` (key, `groups`, `fqdns`) of
the four dev scenarios (russellmitchell, fox, harrison, santos), which share one key scheme:
`internal_employee_N` (groups employee, intranet), `remote_employee_N` (employee, internet,
remote_employee), `ext_user_N` (ext_user, internet), `mail` (dmz, mailserver),
`<org>_mail` (ext_mail, internet), `webserver` (dmz; fqdn `proxy.*`), `cloud_share` (dmz),
`vpn` (dmz), `intranet_server`, `internal_share`, `monitoring` (intranet), `inet-firewall`
(firewall, dnsservers), `inet-dns` (dnsservers, internet). The attacker host (`attacker_0`,
group `attacker`) is not in any rule and is already dropped by the scenario catalogue, so
it, and every other undocumented host or address, is reported as "undocumented". The
simulated internet uses private address ranges (e.g. 192.168.230.0/24 in russellmitchell),
so "private" vs "public" carries little information in this dataset; the tool reports it
truthfully anyway.
