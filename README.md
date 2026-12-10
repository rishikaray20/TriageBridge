# TriageBench-Local

Can small local LLM agents (1.7-3B parameters on the reference laptop, run with Ollama) triage SOC alerts without
silently dismissing attacks?

TriageBench-Local is an open, zero-cost benchmark and reference system for that question.
Everything runs on one machine: no paid APIs, no cloud accounts, no data sent to third
parties. The system is **decision support for analysts, never autonomous alert closure**.

The central hypothesis is that a deterministic *evidence-sufficiency check* before any
DISMISS decision reduces missed attacks: an empty telemetry search counts as negative
evidence only when the telemetry coverage for that host, source and time window is verified.
The domain model makes this explicit: an empty query result cannot exist without a coverage
report ([architecture](docs/architecture.md#the-negative-evidence-rule-in-the-domain)).

## Status (v0.9.0, 2026-12-10)

| Phase | State |
|---|---|
| 1. Data and lab: AIT-LDSv2 and AIT-ADS in a local OpenSearch SIEM, isolated labels, frozen splits | done |
| 2. Agents: 8 coverage-aware tools, hash-chained ledger, 7 LLM strategies including the evidence-sufficiency gate, 3 classical baselines | done |
| 3. Evaluation: resumable runner, DuckDB results, bootstrap CIs, exact McNemar with Holm, reports, dashboard | done |
| Final build: environment doctor, gate diagnosis, prompt-injection hardening, latency profile, reports, dashboard, paper scaffold | done |
| Dev experiments E0, E0b (gate pilot), E4 (classical baselines) | done, exploratory |
| E0r re-timing, E3 ablations, E5 cost/latency (dev) | ready, **blocked on memory** (see `docs/STATUS.md`) |
| Test split | **untouched**; waits for the owner's approval of [docs/preregistration.md](docs/preregistration.md) |

No headline result exists yet: the hypotheses are tested only on the test split. Current
state, numbers and next steps: [docs/STATUS.md](docs/STATUS.md).

## Quick start

Requirements: Docker with Compose, Python 3.12, uv. See [docs/ENVIRONMENT.md](docs/ENVIRONMENT.md).

```bash
uv sync
uv run python -m triagebench env check
uv run python -m triagebench lab up                       # OpenSearch on 127.0.0.1:9200
uv run python -m triagebench data download -s russellmitchell
uv run python -m triagebench data ingest   -s russellmitchell
uv run python -m triagebench data labels build -s russellmitchell
uv run python -m triagebench data report                  # writes docs/data_report.md
uv run python -m triagebench splits freeze                # config/splits.manifest.json + .lock
uv run python -m triagebench splits verify
```

`tb` is installed as a console script too (`uv run tb ...`); on Windows with Smart App
Control use `python -m triagebench` ([why](docs/notes/windows-smart-app-control.md)).

The OpenSearch security plugin is disabled and the port is bound to localhost. This is a
development setup; do not expose it.

## Experiments, reports and the dashboard

```bash
uv run python -m triagebench env doctor                    # memory, WSL cap, OpenSearch, Ollama
uv run python -m triagebench experiment estimate --spec experiments/e3_ablations.yaml
uv run python -m triagebench experiment run      --spec experiments/e3_ablations.yaml   # resumable
powershell scripts/run_detached.ps1 -Spec experiments/e3_ablations.yaml                 # detached
uv run python -m triagebench report build --all            # results/<id>/report/: md, tex, pdf/png
docker compose --profile demo up                           # dashboard on http://127.0.0.1:8000
```

The dashboard is read-only. It serves `results/*/report/dashboard.json` and has four pages:
Overview, Compare, Alert investigation and Ablations. It needs no model, SIEM or dataset.

## Quality gates

```bash
docker compose --profile dev run --rm dev scripts/gates.sh   # ruff, mypy --strict, import-linter, unit tests + coverage
scripts/gates.sh integration                                 # integration tests against OpenSearch
bash scripts/gates.sh security                               # detect-secrets, pip-audit, npm audit (run natively)
cd web && npm run typecheck && npm run lint && npm run coverage && npm run e2e
```

CI (`.github/workflows/ci.yml`) runs the same gates, including the web app and Playwright.
Quality figures: [docs/QUALITY_REPORT.md](docs/QUALITY_REPORT.md).

## Documentation

| Document | Contents |
|---|---|
| [docs/architecture.md](docs/architecture.md) | layers, data flow, query outcomes, extension points |
| [docs/adr/](docs/adr/) | architecture decision records 0001-0027 |
| [docs/datasets.md](docs/datasets.md) | datasets, licences, scenarios, citations |
| [docs/labelling.md](docs/labelling.md) | ground-truth methods and their differences |
| [docs/data_report.md](docs/data_report.md) | generated alert and label statistics |
| [docs/notes/](docs/notes/) | verified facts: sources, formats, field mapping, OpenSearch, dependencies |
| [docs/PLAN_PHASE1.md](docs/PLAN_PHASE1.md) | Phase 1 plan and milestones |
| [docs/PLAN_PHASE2.md](docs/PLAN_PHASE2.md) | Phase 2 plan, work packages, definition of done |
| [docs/agent_design.md](docs/agent_design.md) | Strategies, tool loop, evidence-sufficiency gate |
| [docs/PLAN_PHASE3.md](docs/PLAN_PHASE3.md) | Phase 3 plan, shared contracts, experiment spec format |
| [docs/metrics.md](docs/metrics.md) | every metric and test with its formula and a worked example |
| [docs/preregistration.md](docs/preregistration.md) | hypotheses, metrics and tests fixed before the test split |
| [docs/STATUS.md](docs/STATUS.md) | current state, blocked work and the test-run procedure |
| [docs/QUALITY_REPORT.md](docs/QUALITY_REPORT.md) | quality audit: gates, coverage, complexity, duplication, security |
| [docs/notes/performance.md](docs/notes/performance.md) | latency profile: where investigation time goes |
| [docs/RELEASE.md](docs/RELEASE.md) | release and Zenodo archiving steps |
| [docs/blog.md](docs/blog.md) | plain-language write-up (draft) |
| [paper/](paper/) | LaTeX scaffold; tables come from `results/` |
| [CLAUDE.md](CLAUDE.md) | engineering standards for contributors and coding agents |

## Data and licences

Code: Apache-2.0 ([LICENSE](LICENSE)). The datasets are not redistributed. AIT-LDSv2 is
CC BY-NC-SA 4.0, AIT-ADS is CC BY 4.0, and the authors' per-alert labels are GPL-3.0; derived
indices inherit these terms. Please cite the datasets as listed in
[docs/datasets.md](docs/datasets.md) and this software via [CITATION.cff](CITATION.cff).
