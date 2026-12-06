# Project status and handover (2026-12-06)

Work stopped at Phase 3 **stop point 1**, by owner decision (time box). No test-split alert
has been triaged. Everything below can be checked with the commands in `CLAUDE.md`.

## Done

| Area | State | Where |
|---|---|---|
| Phase 1: data, SIEM, labels, frozen splits | done | `docs/PLAN_PHASE1.md`, `docs/data_report.md` |
| Phase 2: tools, ledger, 8 LLM strategies, gate, baselines | done | `docs/PLAN_PHASE2.md`, `docs/agent_design.md` |
| Phase 2 follow-up: prompts v2, lenient tool arguments, forced causes, no retry on read timeouts | done | ADR 0017 |
| Experiment runner (resumable, retries infrastructure failures, environment capture, estimate, 8 h guard) | done | ADR 0018, `application/experiments/` |
| Results store (DuckDB, one record per attempt, no labels) | done | `adapters/results/` |
| Test-split protection (`--confirm-test`, lock file, post-hoc marking) | done, unused | ADR 0019 |
| Evaluation (FNR, escalation, precision, recall, F1, FPR, cost; bootstrap, clustered bootstrap, exact McNemar, Holm; breakdowns; false-dismissal files) | done | ADR 0020, `docs/metrics.md` |
| Ablation strategies and experiment specs E0, E0b, E1 to E5 | done | `docs/notes/ablations.md`, `experiments/` |
| Pre-registration | **draft, not approved** | `docs/preregistration.md` |

Gates at commit `971ea1f`: ruff, mypy strict (274 files), import-linter 8/8 kept,
1,460 unit tests passed (2 skipped: no git in the container), coverage 99.62 %.

## Dev results so far (exploratory, dev split only)

- **E4 classical baselines**, 100 dev alerts: escalate_all FNR 0.00 (escalation 1.00);
  LightGBM FNR 0.18 [0.08, 0.29] (escalation 0.41); severity threshold FNR 0.30
  [0.18, 0.43] (escalation 0.69). `results/<E4 id>/metrics.json`.
- **E0 timing**, 2 dev alerts x 7 strategies x 2 models: `docs/notes/phase3_dev_timing.md`.
  The machine was short of memory, so the timings are inflated and the wall-time budget was
  hit once.
- **E0b gate pilot**, evidence_sufficient vs react on llama3.2:3b, 4 dev alerts:
  `docs/notes/phase3_dev_pilot.md`. Too small for any claim.

## Not done (in the order it should happen)

1. **Fix memory before any further LLM run.** 7.7 GB RAM with the Docker VM (about 3.8 GB),
   Ollama and desktop apps leaves model weights paged out: calls take 5 to 30 minutes and
   alerts hit the 1,800 s budget, which forces ESCALATE and biases FNR. Close other apps
   and/or cap the Docker VM (`.wslconfig`, a system setting the owner must make).
2. **Re-measure** with `experiments/e0_dev_timing.yaml` on fresh alerts (or after clearing
   the response cache) and update `docs/preregistration.md` section 6.
3. **Owner approval of the pre-registration** (sample A = 10, B = 5, K = 3 per test
   scenario proposed; matrix in section 6). Then build the test sample, write the lock and
   run with `--confirm-test`. Expected 1 to 3 days with memory fixed.
4. Dev experiments E1 (5 strategies x 2 models), E2, E3 ablations and E5: specs exist; each
   is days at the current speed (`tb experiment estimate`).
5. Phase 3 steps 5 to 8, not started: `tb report build` (tables and figures), the dashboard
   (FastAPI and React), `tb reproduce`, the paper scaffold, blog, release tag and the quality
   audit (`docs/QUALITY_REPORT.md`). E6 (Mordor and Sigma) is future work.

## What the owner still has to write or decide

- Approve or change the pre-registration and the test matrix.
- The research narrative and any paper text. No headline result exists yet: the hypotheses
  H1 to H4 are untested on the test split.
