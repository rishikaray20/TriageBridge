# Phase 3 plan: experiments, metrics, statistics, reporting, dashboard, release

Status: in progress (started 2026-12-05). Two stop points: (1) after the runner, metrics and
dev runs work, the owner approves `docs/preregistration.md` and the matrix before any
test-split run; (2) final report.

## Step 0 findings

- Phase 2 Definition of Done holds: 10 strategies through `TriageStrategy`; every n = 20 dev
  ledger verifies (`docs/notes/phase2_dev_runs.md`); static gates green at `cc8f8b6`
  (1,165 unit tests, 99.45 % coverage, 8/8 import contracts).
- Owner-approved Phase 2 follow-ups applied first (ADR 0017): prompt v2, lenient argument
  repair with ledger trace, `ForcedCause` with `infrastructure` kept apart.
- Data volume: the test scenarios hold 1,385,985 alerts (data report). At the measured
  50-2,400 s per alert per LLM configuration on this CPU-only machine, LLM strategies can
  only run on a **pre-registered stratified test sample** (ADR 0019).
- New dependencies import natively (duckdb 2.0.1, matplotlib 3.11.2, numpy); hypothesis is
  pinned to 6.155.7, the last pure-Python release (`docs/notes/dependencies.md`). scipy stays
  unusable natively, so statistics are implemented with numpy and `math.comb`.
- Node 24.11 / npm 11.6 are installed; the web toolchain is verified in its own package.

## Architecture additions

```
domain/experiment.py        RunConfig, DecisionRecord, EnvironmentCapture, AlertSet (lead)
ports/experiments.py        ResultsStore, EnvironmentProbe, AlertSetSource, StrategyBuilder
application/experiments/    ExperimentSpec (pydantic, YAML edge), expansion, runner, estimate,
                            test lock service, progress (no ground truth: contract 8)
adapters/results/           DuckDB ResultsStore
adapters/environment/       git / uv.lock / Ollama digests / prompts / configs probe
adapters/samples/           frozen alert-set files (dev sample from the manifest, test sample)
evaluation/                 metrics, bootstrap, McNemar + Holm, breakdowns, error analysis,
                            test-sample builder (the only runtime package reading labels)
application/strategies/     + ablation variants (gate requirement subsets, same-context review)
experiments/*.yaml          E1-E5 specs; E6 (Mordor) is a stretch goal
interfaces/api + web/       read-only dashboard (after stop point 1)
paper/, docs/blog.md        release material (after stop point 1)
```

## Shared contracts (all packages)

- **Experiment id** = first 16 hex characters of the SHA-256 of the canonical spec JSON
  (`domain.experiment.canonical_hash`). **Config id** = `RunConfig.config_id`.
- **Results store**: one `DecisionRecord` per (experiment, config, alert) attempt; reruns
  append `attempt + 1`; analysis uses `latest_attempts`. Records never contain labels.
- **Resume rule**: a pair is complete when its latest attempt is not `retryable`
  (`forced_cause == infrastructure` is re-run, up to a configurable number of attempts).
- **Spec format** (`experiments/<name>.yaml`):

  ```yaml
  name: e1_published_baselines
  description: Published strategies x two model sizes
  alert_set: dev_sample        # dev_sample | test_sample (test needs --confirm-test)
  limit: 20                    # optional: first N alerts of the frozen order
  models: [llama3.2:3b, qwen3:1.7b]
  seeds: [0]
  temperatures: [null]         # null = strategy default
  flags: {lenient_arguments: true}
  max_attempts: 2              # infrastructure retries per pair
  default_seconds_per_alert: 600   # estimate fallback when nothing was measured
  configs:
    - strategy: react
    - strategy: react
      label: react-steps4
      overrides: {max_steps: 4}
    - strategy: escalate_all
      models: [none]           # per-config override of models / seeds / temperatures
  ```

- **Ledgers**: one JSONL ledger per (runner invocation, config); `DecisionRecord.ledger_path`
  points to it, so every result row links to its evidence trail.
- **Estimate before launch**: remaining pairs x seconds per alert (mean of stored records of
  the same strategy and model, else the spec default). Over 8 hours: stop and ask the owner.

## Work packages

| Package | Files | Depends on |
|---|---|---|
| Foundation (lead) | `domain/experiment.py`, `ports/experiments.py`, `StrategyRegistry.variant`, ADRs 0018-0020, deps | - |
| R. Runner and stores | `application/experiments/`, `adapters/results/`, `adapters/environment/`, `adapters/samples/`, tests | foundation |
| M. Evaluation | `evaluation/` (metrics, stats, breakdowns, error analysis, test-sample builder), `docs/metrics.md`, tests | foundation |
| X. Ablations and specs | ablation strategy variants, `config/strategies.yaml` entries, `experiments/*.yaml`, tests | foundation |
| Integration (lead) | container, CLI (`tb experiment ...`, `tb report ...`), contracts, dev runs, preregistration | R, M, X |
| After stop point 1 | reporting, dashboard (API + web), paper, README, blog, release, quality audit | approval |

## Definition of done for stop point 1

- `tb experiment estimate|run --spec experiments/X.yaml` runs E1-E4 on the dev sample,
  resumes after interruption, records environments, and every ledger verifies.
- `evaluation` computes every metric with CIs and the paired tests on dev results; all
  metric code has hand-computed fixtures and property tests.
- `docs/preregistration.md` and the planned test matrix with time estimates are ready for
  the owner's review. No test-split alert has been triaged.
