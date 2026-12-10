# Project status and handover (2026-12-10, v0.9.0)

The final build is complete except for model runs, which are blocked on memory. No
test-split alert has been triaged, and the test sample has not been drawn.

## Done

| Area | State | Where |
|---|---|---|
| Phase 1: data, SIEM, labels, frozen splits | done | `docs/PLAN_PHASE1.md`, `docs/data_report.md` |
| Phase 2: tools, ledger, LLM strategies, gate, baselines | done | `docs/PLAN_PHASE2.md`, `docs/agent_design.md` |
| Phase 3: runner, results store, evaluation, test-split protection | done | ADRs 0018 to 0020 |
| Environment doctor; runs refuse below 2.5 GB usable memory | done | ADR 0024 |
| Forced-decision bias: system-forced decisions reported separately; cache-aware estimate, alert-major order | done | ADR 0021 |
| Deterministic `enrich_entity`, explicit argument repair | done | ADR 0022 |
| Gate diagnosis: 3 genuine defects fixed, checklist v2, no rule loosened | done | ADR 0023, `docs/notes/gate_diagnosis.md` |
| Security: untrusted data delimited in prompts (v3), report escaping, ledger path confinement, pinned non-root images, secret scan, pip-audit, npm audit | done | ADR 0025 |
| Latency profile: 99.7 % of investigation time is model turns; tools under 1 s at p50 | done ("before" numbers) | `docs/notes/performance.md` |
| `tb report build`: Markdown, booktabs, colour-blind-safe PDF/PNG figures, registry | done | ADR 0026 |
| Read-only dashboard: FastAPI, React, `docker compose --profile demo up` | done | ADR 0027 |
| `tb experiment test-sample --confirm-test` (write-once sample) and `experiments/t1_confirmatory.yaml` | done, unused | `docs/preregistration.md` 6a |
| Paper scaffold, blog draft, release notes, quality audit | done | `paper/`, `docs/blog.md`, `docs/RELEASE.md`, `docs/QUALITY_REPORT.md` |
| Pre-registration | **draft, awaiting approval** | `docs/preregistration.md` |

Gates at v0.9.0: ruff, mypy strict, import-linter 8/8 kept, 1,723 unit tests passed,
coverage 98.75 %. Web: 14 tests, 100 % lines, 82.85 % branches; Playwright smoke test;
no known vulnerabilities (pip-audit, npm audit).

## Experiments

| Experiment | Spec | State | Resume or start |
|---|---|---|---|
| E0 dev timing | `e0_dev_timing.yaml` | done (starved memory) | - |
| E0b gate pilot | `e0b_dev_gate_pilot.yaml` | done (4 alerts; before checklist v2) | - |
| E4 classical baselines | `e4_classical.yaml` | done (100 dev alerts) | - |
| **E0r re-timing** | `e0r_dev_retiming.yaml` | not started: memory | `powershell scripts/run_detached.ps1 -Spec experiments/e0r_dev_retiming.yaml` (estimate 7.4 h at starved rates) |
| **E3 ablations** | `e3_ablations.yaml` (10 dev alerts) | not started: memory; estimate 38.5 h at starved rates, which is over the 8 h ask-first limit | same script with `experiments/e3_ablations.yaml`, after the owner agrees |
| **E5 cost/latency** | `e5_cost_latency.yaml` | not started: memory; 25.7 h at starved rates; qwen3:4b (2.5 GB) does not fit with the SIEM on this machine | same script, after the owner agrees |
| E1, E2 (dev) | `e1_*.yaml`, `e2_*.yaml` | not started | after T1 |
| E6 second dataset | none | design only | `docs/notes/e6_mordor_sigma.md` |
| **T1 confirmatory (test)** | `t1_confirmatory.yaml` | **not started; needs approval** | `docs/preregistration.md` section 6a |

All runs are resumable: running the same command again continues where it stopped.
Progress: `uv run python -m triagebench experiment status --spec <spec>`.

## Why the model runs are blocked

`tb env doctor` on 2026-12-10 reported 0.7 to 1.5 GB usable memory, but 2.5 GB is needed.
The Docker VM (OpenSearch) takes about 3 GB and VS Code about 2.1 GB of the 7.7 GB. Under
that pressure model weights are paged out, turns take minutes, and investigations hit
their wall-time budget. That forces ESCALATE and biases the miss rate the study measures
(`docs/notes/phase3_dev_timing.md`). To unblock: restart Windows, then open only Docker
Desktop and one terminal (or one VS Code window), and run `tb env doctor` until it passes.

## Next steps, in order

1. Free memory; `tb env doctor` passes.
2. Run E0r (about 2 to 7 h). Replace the "Re-timing status" paragraph in
   `docs/preregistration.md` section 6 with its numbers, and choose the 60-alert matrix or
   the llama-only fallback.
3. The owner approves the pre-registration in writing.
4. Test run, section 6a: ingest test telemetry, `experiment test-sample --confirm-test`,
   `experiment run --spec experiments/t1_confirmatory.yaml --confirm-test`.
5. `report build --all`, then fill in the paper's results and abstract.
6. E3 and E5 on dev (exploratory).

## What the owner still has to write or decide

- Approve or change the pre-registration and the test matrix.
- Agree to E3 and E5 (each over 8 h), or ask for a smaller matrix.
- Paper text: abstract, related work (no reference read yet), discussion, authors.
