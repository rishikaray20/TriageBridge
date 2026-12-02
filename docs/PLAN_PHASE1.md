# Phase 1 plan

Phase 1 delivers the repository, engineering standards, the hexagonal skeleton, the domain
model, the local lab, one fully ingested AIT scenario with isolated ground truth, frozen
splits, the `tb` CLI, tests and CI. LLM agents (Phase 2) and experiments (Phase 3) are out of
scope, but their ports and types are defined now so they slot in without edits.

## Facts verified before planning

All are recorded with sources in [notes/](notes/).

- AIT-LDS V2.1 (Zenodo 19483937, concept DOI 10.5281/zenodo.5789063) re-publishes the eight
  V2.0 archives with identical MD5s and adds `*_no-pcaps.zip` variants of 0.5-1.3 GB.
  Licence CC-BY-NC-SA-4.0.
- AIT-ADS (Zenodo 8263181) is a 96 MB archive with `<scenario>_wazuh.json` (Wazuh + Suricata)
  and `<scenario>_aminer.json` per scenario, plus `labels.csv` (attack-phase time windows).
  Licence CC-BY-4.0.
- The dataset authors' analysis code (github.com/ait-aecid/alert-data-set, GPL-3.0) defines
  two per-alert labels: `time_label` (attack phase by time window) and `event_label` (alert
  linked to a labelled log line or netflow). Their precomputed `alerts_csv.zip` holds both
  labels, one row per alert, in file order. For russellmitchell it aligns 45,544/45,544
  rows with the alert files (description and agent IP match on every row).
- Wazuh `@timestamp` equals the original event time (UTC); alert `id` is unique per scenario.
  AMiner alerts have no id.
- OpenSearch and OpenSearch Dashboards 3.10.0 are the newest images older than two weeks.

## Milestones (each ends with all gates green and one conventional commit)

| # | Milestone | Main outputs |
|---|---|---|
| M0 | Environment and plan | `docs/ENVIRONMENT.md`, this plan, ADRs 0001-0009 |
| M1 | Repository and standards | `pyproject.toml`, `uv.lock`, ruff/mypy/pytest/import-linter config, pre-commit, `CLAUDE.md`, `.gitignore`, `.gitattributes`, LICENSE, CITATION.cff |
| M2 | Domain model | `domain/` entities, value objects, `QueryResult`, `CoverageReport`, Phase 2 types, unit tests |
| M3 | Ports, application services, registry | `ports/`, `application/`, `ParserRegistry`, contract-test suites |
| M4 | Lab stack | `docker-compose.yml`, `.env.example`, compose lab adapter, `tb lab up/down/status` |
| M5 | Dataset acquisition | Zenodo provider with resume + MD5, `docs/datasets.md`, `docs/notes/dataset_formats.md`, `tb data download` |
| M6 | Parsing and ingestion | log parsers, telemetry and alert ingestion into OpenSearch, `tb data ingest` |
| M7 | Ground truth | label providers, SQLite repository, leakage tests, `docs/labelling.md`, `tb data labels build` |
| M8 | Report and splits | `tb data report` -> `docs/data_report.md`, `config/splits.yaml`, `tb splits freeze` |
| M9 | CI and docs | GitHub Actions, README, `docs/architecture.md`, final gate run |

## Package layout

```
src/triagebench/
  domain/            entities, value objects, enums, errors (stdlib only)
  ports/             Protocols: AlertSource, AlertWriter, TelemetryWriter, TelemetryQuery,
                     CoverageInspector, GroundTruthRepository, LabelProvider, DatasetProvider,
                     LogParser, LabController, ToolProbe, ReportWriter, SplitStore, ProgressSink
  application/       use cases: env check, lab, download, ingest, labels, report, splits
  adapters/
    opensearch/      client factory, index templates, writers, query, coverage
    datasets/ait/    Zenodo provider, scenario layout, alert readers, log parsers
    ground_truth/    label providers + SQLite repository (import-isolated)
    storage/         split manifest store, markdown report writer
    system/          docker compose lab controller, tool probes
  bootstrap/         settings (pydantic-settings + YAML), structlog, composition roots
  interfaces/cli/    Typer app `tb`
  evaluation/        placeholder (only other package allowed to read ground truth)
```

## Work order

M0 -> M1 -> M2 -> M3 -> M4 -> M5 -> M6 -> M7 -> M8 -> M9. Domain and ports come before
adapters so every adapter is written against a contract test. The downloads started in M0
(about 620 MB) so the real files could be inspected before any parser was written.

## Risks and mitigations

| Risk | Mitigation |
|---|---|
| 7.7 GB RAM, Docker VM capped at 3.9 GB | 1 GB OpenSearch heap; Dashboards in an optional profile; bulk batches sized by bytes; ingest one log file at a time |
| Telemetry volume of a whole scenario (millions of lines) on a slow CPU | streaming parsers, bulk API, resumable per-file checkpoints, deterministic ids so re-runs are idempotent |
| Label leakage into the SIEM | labels never parsed by the ingest path; `labels/`, `processing/`, `rules/`, `dataset.yml` and the attacker host (whose `attacks.log` is the attack timeline) are excluded; strict index mappings; integration test scans mappings and documents; import-linter isolates `adapters.ground_truth` |
| Positional join to the authors' label CSV could silently misalign | every row is checked against the alert's description, agent IP and timestamp; any mismatch aborts the build |
| AIT-LDS licence is NC-SA, incompatible with committing excerpts in an Apache-2.0 repo | test fixtures are synthesised to mirror the formats; no dataset lines are committed |
| Phase 2 model size vs. RAM | recorded in ENVIRONMENT.md and raised as an open question |
| Windows host vs. Linux CI | LF line endings forced by `.gitattributes`; paths via `pathlib`; CI runs on Ubuntu |

## Decisions

See [adr/](adr/). ADRs 0001-0009 are written in M0; later decisions get new ADRs.
