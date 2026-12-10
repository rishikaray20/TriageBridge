# E6: a second dataset (OTRF Security-Datasets + SigmaHQ via pySigma), design only

Status: **not built**, by decision (final build brief: "do NOT half-build it on this
hardware"). This note records what E6 would need, so it can be built later on a bigger
machine. Facts are from `paper_sources.md` (checked 2026-12-10); anything marked
TODO-VERIFY there must be checked first.

## Why

Every result so far comes from one dataset family (AIT-LDSv2 telemetry with AIT-ADS
alerts, Linux and web servers). E6 asks whether the gate's effect on false dismissals
holds on Windows host telemetry with alerts from a different rule set.

## Pieces and how they fit the architecture

| Piece | Source | Fits as |
|---|---|---|
| Telemetry | OTRF Security-Datasets (`datasets/atomic/windows`, `compound/`); licence: LICENSE file MIT, README inconsistent (TODO-VERIFY) | a new `LogParser` per file format in the parser table, ingested into its own OpenSearch indices |
| Alerts | SigmaHQ rules (DRL 1.1), converted with pySigma 2.4.0 (LGPL-2.1) and `pysigma-backend-opensearch` 2.1.0 (LGPL-3.0) into OpenSearch queries, run over the ingested telemetry | a new alert source adapter. Rule hits become `Alert`s and never carry labels |
| Ground truth | each dataset's documented attack window and technique: which events belong to the simulated attack | a new `LabelProvider` with its own method version (`otrf-window-v1`). Labels stay in `adapters/ground_truth` and SQLite (ADR 0009) |
| Splits | by dataset (scenario), frozen like ADR 0007 | `config/splits.yaml` gains a new family; existing splits are unchanged |
| Tools | unchanged; `CoverageInspector` needs the new sources' expected rates (calibrated like `coverage_calibration.md`) | config only |
| Checklists | `config/checklists.yaml` needs rule groups for Windows alerts | new checklist version, owner-reviewed |

## Open questions before building

1. Benign alerts: atomic datasets are recorded around one technique, so most Sigma hits
   may be attacks. A useful FNR/escalation trade-off needs benign hits. Options: compound
   datasets with background activity, or a benign Windows corpus (none chosen).
2. File formats and the "Mordor" history (TODO-VERIFY in `paper_sources.md`).
3. Licence compatibility of redistributing derived indices: do not redistribute; document
   download steps only, as for AIT.
4. Sizes: unknown. Check the total download size against the 10 GB ask-first limit.

## Cost on this machine

On the reference laptop (7.7 GB RAM) one LLM alert takes minutes, and ingestion plus a
second OpenSearch index family would compete with the model for memory. E6 should run on a
machine with at least 16 GB RAM.
