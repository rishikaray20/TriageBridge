# 0009. What is never ingested into the SIEM

Date: 2026-12-02. Status: accepted (revised 2026-12-02 after inspecting russellmitchell).

## Context

The agent's only window into the data is OpenSearch. Anything there that encodes ground
truth would invalidate the benchmark.

## Decision

The ingest path reads only `gather/<host>/logs/**` of an AIT-LDS scenario, and only for hosts
in the scenario's monitored inventory. It never reads:

- `labels/`, `processing/` (except `processing/config/servers.yaml`, which is read for the host
  inventory only: names, groups, IP addresses), `rules/`, `environment/` and `dataset.yaml`
  (labels, labelling rules, simulation scripts and timing);
- attacker hosts. Every inventory entry in the `attacker` group is dropped by the scenario
  catalogue, and `attacker_0` is also listed in `excluded_hosts` in
  `config/datasets/ait.yaml`. Attacker logs such as `attacks.log` list attack steps and times.
  Dropping attacker hosts also keeps their IP addresses out of the scenario's host list;
- log files that are simulation artefacts or engine internals (`excluded_log_globs`):
  `sm.log*` (the user-simulation driver, which narrates simulated behaviour),
  `suricata/stats.log*`, `suricata/suricata*.log*`, `suricata/fast.log*` (duplicates the
  `alert` records in `eve.json`), `logstash/*` (system metrics), `journal/*` (binary), `downloads/*`,
  `redis/*` and `shorewall-init.log*`. Suricata `stats` records inside `eve.json` are skipped by
  the parser.

Index templates use `dynamic: strict`, so unknown fields are rejected rather than mapped, and
the telemetry mapping is generated from the domain's field allowlist (`ECS_FIELDS`). The raw
alert JSON is kept in `_source` but not indexed (`enabled: false`).

Two tests guard this:

- an integration test scans every mapping and a sample of documents in test indices and in
  the lab's real `telemetry-*` and `alerts-*` indices for label-like field names (`label`,
  `attack`, `malicious`, `ground_truth`, `is_attack`, `verdict`, `phase`). One name is allowed:
  `raw.data.alert.metadata.attack_target`, which is Emerging Threats signature metadata (for
  example `Web_Server`) that Suricata attaches to its own alerts at detection time. It is
  detector output, not ground truth;
- an import-linter contract makes the ground-truth adapters unreachable from domain, ports,
  application, the OpenSearch adapters, the dataset adapters, storage and system adapters.

## Consequences

Agents cannot see attacker-side logs. That is realistic: a SOC does not have the attacker's
shell history.
