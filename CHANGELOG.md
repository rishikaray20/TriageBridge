# Changelog

All notable changes. Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

## [0.9.0] - 2026-12-10

Final build. The test split is untouched; the pre-registration awaits approval.

### Added

- `tb env doctor` and a runner refusal below 2.5 GB usable memory (ADR 0024).
- Cache-aware estimates, alert-major run order, and system-forced decisions reported
  separately from model decisions (ADR 0021).
- Prompts v3: alert and tool text inside delimited, neutralised untrusted-data blocks;
  report escaping for Markdown and LaTeX; ledger reads confined to the runs directory
  (ADR 0025).
- Images pinned by digest and run as non-root; detect-secrets, pip-audit and npm audit in
  the gates and CI.
- `tb report build`: Markdown and booktabs tables, colour-blind-safe PDF/PNG figures from
  a section registry (ADR 0026).
- Read-only dashboard (FastAPI and React), `docker compose --profile demo up` (ADR 0027).
- `tb experiment test-sample --confirm-test`: write-once stratified test sample.
- Specs `e0r_dev_retiming` (re-timing) and `t1_confirmatory` (pre-registered test run).
- `scripts/latency_profile.py` and `docs/notes/performance.md`.
- `scripts/run_detached.ps1` for detached, resumable runs.
- Paper scaffold (`paper/`), blog draft, release notes, quality report, E6 design note.

### Changed

- Deterministic `enrich_entity` status; explicit, recorded argument repair (ADR 0022).
- Checklist v2: the three gate defects found in the diagnosis are fixed, and no
  requirement is loosened (ADR 0023).
- E3 ablations run on 10 dev alerts, not 20.
- `config/reports.yaml` version 2: entries for e0r and e3; existing entries unchanged.
- OpenSearch starts only with the `lab` or `dashboards` profile, or when named.

### Removed

- Unused `OpenSearchGateway.delete_index` and the `JsonSchema` alias (dead code).


### Phase 3 (in progress, stopped at stop point 1)

- Experiment specs (`experiments/*.yaml`, id = content hash), resumable runner with
  infrastructure retries, environment capture and time estimates (ADR 0018).
- DuckDB results store, one record per decision attempt, never with labels.
- Test-split protection: `--confirm-test`, lock file, post-hoc marking (ADR 0019).
- Evaluation package: metrics, seeded bootstrap and scenario-clustered bootstrap CIs, exact
  McNemar with Holm, breakdowns, false-dismissal reports (ADR 0020, `docs/metrics.md`).
- Ablation strategies (negative-evidence rule, no `check_coverage`, coverage-blind,
  same-context review, strict arguments) and specs E0, E0b, E1 to E5.
- Draft pre-registration (`docs/preregistration.md`).

### Fixed

- Read timeouts to the model server are no longer retried, which queued duplicate requests;
  default request timeout 1,800 s (ADR 0017 addendum).
- The response cache works from the runner's worker threads.

### Phase 2 follow-up (ADR 0017)

- Prompts v2 (host and IP on separate lines, tool-argument conventions).
- Lenient repair of list-as-string and host-with-IP tool arguments, recorded in the ledger.
- `ForcedCause` on every forced ESCALATE.

## Phase 2

- Tools over the SIEM, hash-chained run ledger, eight LLM strategies including the
  evidence-sufficiency gate, classical baselines (escalate-all, severity threshold, LightGBM).

## Phase 1

- AIT-LDS v2 ingestion into OpenSearch, ground-truth labels in SQLite only, frozen
  dev/test splits, leakage tests and import contracts.
