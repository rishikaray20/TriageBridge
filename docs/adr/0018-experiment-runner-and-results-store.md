# 0018. Experiment specs, resumable runner and DuckDB results store

Date: 2026-12-05. Status: accepted (Phase 3).

## Context

Phase 3 runs a matrix of strategies x models x seeds x ablations over frozen alert lists on
one CPU-only machine where a single LLM decision takes minutes. Runs will be interrupted
(memory pressure, reboots, Ctrl-C) and must resume without redoing work or double-counting.
Every number in the paper must be regenerated from raw stores, and each must be traceable
to the code, prompts, configs, models and data that produced it.

## Decision

- **Specs are YAML files** under `experiments/`, validated by a pydantic `ExperimentSpec` at
  the edge. The experiment id is the content hash of the canonical spec, so editing a spec
  creates a new experiment instead of silently mixing results.
- A spec expands into `RunConfig`s (domain): strategy variant (`StrategyRegistry.variant`
  with parameter overrides and a label) x model x seed x temperature. Per-config `models`
  etc. override the experiment lists (model-free baselines use `[none]`).
- **`ExperimentRunner`** (application, no ground truth): orders work by model to avoid model
  reloads, skips pairs whose latest attempt is complete, re-runs infrastructure failures up
  to `max_attempts`, uses a bounded worker pool (default 1, since one local Ollama is the
  bottleneck), stops scheduling on Ctrl-C and lets running decisions finish, and reports
  progress with an ETA. Writes happen on the calling thread (single writer).
- **Results store**: DuckDB file (`data/results/results.duckdb`), append-only tables
  `decisions` (one `DecisionRecord` per attempt) and `environments`. DuckDB loads natively
  here, answers analytical queries in SQL, and exports Parquet for release bundles.
- **Environment capture** per invocation: git SHA and dirty flag, `uv.lock` SHA-256, Ollama
  model digests, SHA-256 of every prompt template, of the strategy, checklist, model and
  default configs, the split manifest hash, Python/platform and `docs/ENVIRONMENT.md`.
- **Estimate first**: remaining pairs x measured mean seconds per alert of the same strategy
  and model (else the spec default). Above 8 hours the CLI refuses to start without
  `--accept-estimate`, so the owner decides.
- Experiment-wide `flags` (e.g. `lenient_arguments`) reach strategies through the
  `StrategyBuilder` port; the container maps them to differently wired tool registries.

## Consequences

- Results are reproducible and auditable: row -> ledger -> environment capture.
- Records carry no labels; `evaluation` joins labels at analysis time (ADR 0009).
- DuckDB is a new native dependency; if it ever fails to load, the store port allows a
  SQLite or Parquet adapter without touching the runner.
