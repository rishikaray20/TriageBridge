# TriageBench-Local

Can small local LLM agents (7-14B parameters, run with Ollama) triage SOC alerts without
silently dismissing attacks?

TriageBench-Local is an open, zero-cost benchmark and reference system for that question.
Everything runs on one machine: no paid APIs, no cloud accounts, no data sent to third
parties. The system is **decision support for analysts, never autonomous alert closure**.

The central hypothesis is that a deterministic *evidence-sufficiency check* before any
DISMISS decision reduces missed attacks: an empty telemetry search counts as negative
evidence only when the telemetry coverage for that host, source and time window is verified.
The domain model makes this explicit: an empty query result cannot exist without a coverage
report ([architecture](docs/architecture.md#the-negative-evidence-rule-in-the-domain)).

## Status

**Phase 1 (data and lab foundation): done.** The lab stack, dataset download and
verification, log parsing and ingestion into OpenSearch, alert loading, isolated ground truth,
the data report and frozen splits.

**Phase 2 (agents): code complete, dev-sample runs in progress.** LLM layer (Ollama,
OpenAI-compatible, response cache), eight coverage-aware investigation tools, a hash-chained
investigation ledger, seven LLM strategies (direct prompt, ReAct, self-consistency,
self-refine, CoVe, evidence-sufficient with a deterministic gate, and its challenger
ablation) and three classical baselines (escalate-all, severity threshold, LightGBM), all
behind one `TriageStrategy` interface. See [docs/PLAN_PHASE2.md](docs/PLAN_PHASE2.md) and
[docs/agent_design.md](docs/agent_design.md). Phase 3 (evaluation) is not started.

Headline numbers are in [docs/data_report.md](docs/data_report.md).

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

## Quality gates

```bash
scripts/gates.sh               # ruff, ruff format, mypy --strict, import-linter, unit tests + coverage
scripts/gates.sh integration   # integration tests against OpenSearch
docker compose --profile dev run --rm dev scripts/gates.sh   # the same, in Linux
```

CI (`.github/workflows/ci.yml`) runs the same script, with an OpenSearch service container
for the integration job.

## Documentation

| Document | Contents |
|---|---|
| [docs/architecture.md](docs/architecture.md) | layers, data flow, query outcomes, extension points |
| [docs/adr/](docs/adr/) | architecture decision records 0001-0010 |
| [docs/datasets.md](docs/datasets.md) | datasets, licences, scenarios, citations |
| [docs/labelling.md](docs/labelling.md) | ground-truth methods and their differences |
| [docs/data_report.md](docs/data_report.md) | generated alert and label statistics |
| [docs/notes/](docs/notes/) | verified facts: sources, formats, field mapping, OpenSearch, dependencies |
| [docs/PLAN_PHASE1.md](docs/PLAN_PHASE1.md) | Phase 1 plan and milestones |
| [docs/PLAN_PHASE2.md](docs/PLAN_PHASE2.md) | Phase 2 plan, work packages, definition of done |
| [docs/agent_design.md](docs/agent_design.md) | Strategies, tool loop, evidence-sufficiency gate |
| [CLAUDE.md](CLAUDE.md) | engineering standards for contributors and coding agents |

## Data and licences

Code: Apache-2.0 ([LICENSE](LICENSE)). The datasets are not redistributed. AIT-LDSv2 is
CC BY-NC-SA 4.0, AIT-ADS is CC BY 4.0, and the authors' per-alert labels are GPL-3.0; derived
indices inherit these terms. Please cite the datasets as listed in
[docs/datasets.md](docs/datasets.md) and this software via [CITATION.cff](CITATION.cff).
