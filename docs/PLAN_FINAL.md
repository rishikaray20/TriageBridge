# Final build plan: fixes, reporting, dashboard, release v0.9.0

Status: complete except the model runs of Steps 5 ("after" numbers), 6 and 9, which are
blocked on memory (2026-12-10; see `docs/STATUS.md`). Started 2026-12-09. The test split stays untouched until the owner
approves `docs/preregistration.md` in chat (Step 11, the one human gate).

## Step 0 findings (verified 2026-12-09)

| Claim in the brief | Verified | Note |
|---|---|---|
| last commit 9829bdb, clean tree | yes | branch `main` |
| Ollama 0.40.21, llama3.2:3b and qwen3:1.7b | yes | no model loaded at start |
| OpenSearch green, 19 primaries | yes | image `opensearchproject/opensearch:3.10.0`, heap 1 GB |
| gates green, 1,463 tests | see below | 1,465 selected unit tests at 9829bdb (36 deselected) |
| E0, E0b, E4 in the results store | yes | ids bb25aa844155a247, da657d640d8cdcd9, 781ad935ec3a7daf, plus the stopped 6-alert extension 3862ca214136b8ef |
| memory | 0.7 GB free of 7.7 GB | no `.wslconfig`; Docker VM 3.94 GB; Chrome 1.45 GB, VS Code 1.2 GB, Roblox running |
| issue 6 "one strategy across all alerts" | partly | the plan already groups by model; within a model it is config-major |

### Early gate-pilot findings (detail in `docs/notes/gate_diagnosis.md`)

The ledgers show that the gate's escalations of benign alerts are not only "the model chose
ESCALATE". Three defects make the gate impossible to pass:

1. The gate's checklist message says `search_events (source=apache.access)`; the argument
   is `sources` (a list). The model copies the message and gets "Extra inputs are not
   permitted", so the required check can never pass.
2. Coverage is "complete" only without a single empty 60-minute bucket in the window. A
   24 h window over a sparse source (`apache.error`) is almost never complete, and
   `TimeWindow.contains` is half-open, so a window that *ends* at the alert time never
   contains the alert.
3. `enrich_entity` reports `empty_no_coverage` for any IP that is not a documented asset,
   though the address class is always known.

## Milestones (one conventional commit each, all gates green, pushed)

| # | Milestone | Main outputs | Risk |
|---|---|---|---|
| 1 | Memory and `tb env doctor` | `.wslconfig` (backed up), Ollama user env vars, `EnvironmentDoctor`, runner refusal without `--force` | WSL restart stops OpenSearch; must come back healthy |
| 2 | Issues 3-7 and forced-decision bias | enrich fix, argument aliases (counted), cache-aware estimate, alert-major queue, `.gitattributes`, metrics excluding forced causes | changing tool status semantics shifts gate behaviour (ADR) |
| 3 | Gate diagnosis | `docs/notes/gate_diagnosis.md`, checklist v2 only for genuine defects, ADR, regression tests | temptation to loosen rules: forbidden |
| 4 | Security hardening | prompts v3 with delimited untrusted data, adversarial fixtures, path confinement, pinned images, secret scan and audits | new prompt version invalidates cache (timings re-measured in 6) |
| 5 | Latency | baseline and after numbers in `docs/notes/performance.md`, pooled clients, per-alert tool cache, `num_ctx` sizing | optimisations must not change decisions |
| 6 | Dev re-timing | fresh dev alerts, zero budget/infrastructure forced, preregistration section 6 | hours of compute; runs detached |
| 7 | Reporting | `tb report build`, Report/Figure registry, MD + LaTeX + PDF/PNG | none |
| 8 | Dashboard and demo | FastAPI (read-only), React app, demo bundle, `docker compose --profile demo up` | bundle size, Playwright on this machine |
| 9 | E3, E5 (dev) | detached resumable runs, partial reports | compute time |
| 10 | Docs, paper, blog, release | README, `paper/`, `docs/blog.md`, CHANGELOG, STATUS, tag v0.9.0 | never invent references |
| 11 | Quality audit, then STOP | `docs/QUALITY_REPORT.md`; owner approval for the test run | - |

Order: 1 before any LLM run; 2-5 before 6 (timings must reflect final prompts and code);
7-8 run while 6 and 9 compute.

## ADRs written in this phase

- 0021 Cache-aware estimate, alert-major run order, system-forced decisions.
- 0022 Deterministic `enrich_entity`, explicit argument repair, gate message syntax.
- 0023 Gate diagnosis fixes (checklist v2), if the diagnosis finds genuine defects.
- 0024 Environment doctor and memory limits.
- 0025 Untrusted data in prompts (prompts v3) and output escaping.
- 0026 Reporting registry (tables and figures).
- 0027 Read-only dashboard and demo bundle.

## Risks

- Compute: one CPU-only laptop; every LLM experiment is hours. Long runs are detached and
  resumable; reports are built from whatever has finished.
- Changing prompts, tools or the checklist invalidates dev timings and the response cache.
  All such changes land before Step 6.
- Gate changes are the most sensitive point of the study: every change is a defect fix with
  a ledger citation, an ADR and a new checklist version, never a loosening for its own sake.
