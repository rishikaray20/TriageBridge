# 0006. Ground-truth labelling methods

Date: 2026-12-02. Status: accepted.

## Context

AIT-ADS ships `labels.csv` with attack-phase time windows per scenario, not per-alert labels.
The dataset authors' analysis code (`analyze.py` in github.com/ait-aecid/alert-data-set,
GPL-3.0) defines two per-alert labels and publishes them in `alerts_csv/alerts_csv.zip`:

- `time_label`: the attack phase whose window contains the alert time, else false positive.
- `event_label`: the alert's raw log line matched to a labelled line in AIT-LDSv2 (audit
  lines split on `type=`), or, for Suricata alerts, matched to a labelled AIT-NDS netflow.

For russellmitchell the two disagree on 1,061 of 45,544 alerts. 1,057 alerts fall inside an
attack window but are not linked to attack events (mostly in the one-hour `dnsteal` window),
and 4 are the reverse.

## Decision

Store labels per method version in the ground-truth repository:

- `ait-event-v1` (primary): `is_attack = event_label != "-"`, `attack_step = event_label`.
  Joined to alerts by position in file order. Every row is checked against the alert's rule
  description, agent IP and timestamp, and any mismatch aborts the build.
- `ait-time-v1` (secondary, for sensitivity analysis): computed by us from `labels.csv` with
  half-open windows `[start, end)`; `attack_step` is the phase name.

Phase 3 reports headline metrics on `ait-event-v1` and a sensitivity analysis on
`ait-time-v1`. Phase 1 does not re-derive event labels, because Suricata labels need AIT-NDS.
A re-derivation for log-based alerts is a candidate `ait-event-v2`.

All label-producing and label-storing code lives in `triagebench.adapters.ground_truth`,
which import-linter isolates (ADR 0001).

## Consequences

The primary labels are the dataset authors' own, which makes the benchmark defensible. The
build depends on a file in a GitHub repository, so its commit and MD5 are pinned in config
and recorded in `docs/datasets.md`.
