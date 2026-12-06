# Changelog

All notable changes. Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
No release has been tagged yet.

## [Unreleased]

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
