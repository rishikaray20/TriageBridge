# Phase 3 dev timing run (E0)

Experiment `experiments/e0_dev_timing.yaml`, id `bb25aa844155a247`, invocation
`20261205T114027Z-f09f13c2`, 2026-12-05 11:40 to 18:25 UTC (wall 24,319 s). Dev sample,
first 2 alerts, 7 configs x 2 models = 28 pairs. Metrics: `results/bb25aa844155a247/`
(`tb report metrics --spec experiments/e0_dev_timing.yaml --reference evidence_sufficient`).

## Attempts

Attempt 1 failed on every pair with `SQLite objects created in a thread can only be used in
that same thread` (response cache used from the runner's worker thread). Recorded as
`forced_cause = infrastructure` and retried by the runner as attempt 2 after the fix
(`SqliteResponseStore` with `check_same_thread=False` and a lock). All numbers below are
attempt 2 (`latest_attempts`).

## Seconds per alert (attempt 2)

| config | llama3.2:3b | qwen3:1.7b |
|---|---|---|
| direct_prompt | 695, 666 | 71, 81 |
| react | 619, 1813 (budget) | 1319, 1972 |
| self_refine | 498, 775 | 608, 528 |
| cove | 563, 127 | 487, 119 |
| self_consistency | 577, 3951 | 1546, 625 |
| evidence_sufficient | 1829, 1843 | 1900, 1047 |
| evidence_sufficient_challenger | 1, 0 | 1, 0 |

Mean tokens per alert (prompt + completion): llama3.2:3b 400 (direct) to 21,000
(self_consistency); qwen3:1.7b 500 to 81,000. qwen3 thinks before answering, so it uses
about 4 times as many tokens.

## Caveats

- **Memory.** Free RAM was 130 to 300 MB throughout. llama-server's working set fell to
  0.4 GB of about 4 to 5 GB committed, so weights were paged in on every call. Phase 2 measured
  direct_prompt at about 50 s with free memory; here it took 680 s on llama3.2:3b.
- **Budget hit.** react, llama3.2:3b, second alert: forced ESCALATE after 1,812 s
  (`forced_cause = budget`, react's wall-time budget is 1,800 s). evidence_sufficient on
  llama3.2:3b took about 1,840 s twice, two thirds of its 2,700 s budget. direct_prompt
  (budget 600 s) took 666 to 695 s without being forced, because the budget is checked
  before each model call and direct_prompt makes only one. Starvation therefore changes
  decisions, not only timings; see the precondition in `docs/preregistration.md` section 6.
- **Cache sharing.** The response cache is keyed by model, messages and parameters, so
  configs share identical turns: the first investigation turns of evidence_sufficient,
  self_refine and cove were cache hits from react, and evidence_sufficient_challenger was
  entirely cached because evidence_sufficient escalated both alerts (the challenger reviews
  only DISMISS). Real per-config cost on a fresh alert is higher than its own row for the
  later configs and lower for react.
- **n = 2, both benign.** Decisions say nothing about FNR; this run measures cost and
  checks that every strategy completes end to end through the runner.
