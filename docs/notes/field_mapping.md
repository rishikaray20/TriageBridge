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
