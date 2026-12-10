# Pre-registration: TriageBench-Local test-split evaluation

Status: **DRAFT, awaiting owner approval** (stop point 1). Written 2026-12-05 and updated
2026-12-10 for the final-build fixes (sections 3 and 6), before any test-split alert was
triaged. After approval this file is frozen; any later change goes to
"Deviations" with a date and reason, and affected results are reported as post-hoc.

## 1. Research question and hypotheses

Can a small, local, open-weight LLM agent triage SOC alerts without silently dismissing
real attacks?

- **H1 (primary).** A deterministic evidence-sufficiency gate before DISMISS
  (`evidence_sufficient`) produces a lower false-negative rate (FNR) on attack alerts than
  the same agent without the gate (`react`), for each model.
- **H2 (primary).** The gate lowers FNR more than LLM self-reflection does:
  `evidence_sufficient` has a lower FNR than each of `self_refine`, `cove` and
  `self_consistency`, for each model.
- **H3 (secondary).** A separate-context challenger after the gate
  (`evidence_sufficient_challenger`) lowers FNR further than the gate alone.
- **H4 (secondary, cost).** The gate's FNR reduction costs analyst workload: we report the
  escalation rate of every configuration against `escalate_all` (1.0) and
  `severity_threshold`, without a directional hypothesis.

Ablations (negative-evidence rule, check_coverage removed, same-context review, step budget,
model size, strict arguments) are **exploratory**: reported with confidence intervals and
uncorrected p-values clearly labelled as such.

## 2. Data

- Test scenarios (frozen, ADR 0007): shaw, wardbeck, wheeler, wilson. Labels: primary method
  `ait-event-v1`; `ait-time-v1` as a labelling-sensitivity analysis.
- **Test sample (ADR 0019)**, built once after approval with seed `20261205`: per scenario
  `A` attack and `B` benign alerts, at most `K` per (rule id, label), deterministic
  redistribution when a stratum is short. Proposed: A = 10, B = 5, K = 3 (see section 6).
  The sample file and its SHA-256 are recorded in the test lock.
- Classical baselines are additionally scored on all test alerts (secondary, descriptive).

## 3. Configurations (frozen at approval)

Latest prompt versions at the approved commit: prompts v3 with delimited untrusted data
(ADR 0025; `react/system@v3`, `common/alert@v3`, `common/tool_result@v3`, `direct/system@v2`,
`challenger/system@v2`, `challenger/evidence@v2`). `config/checklists.yaml` version 2 (gate
defects fixed in ADR 0023, no requirement loosened). `config/strategies.yaml` at the approved
commit. Lenient arguments on, with explicit repair recorded (ADR 0022). `num_ctx` 8192,
temperature 0 (self-consistency 0.7, seeds 101/202/303), seed 0. Models: llama3.2:3b
(digest a80c4f17) and qwen3:1.7b (digest 8f68893c685c), see section 6. All tuning happened
on dev scenarios. The environment capture (prompt, config and model hashes) is written to
the test lock and checked on every later run.

## 4. Metrics (definitions in `docs/metrics.md`)

- **Primary:** FNR on attack alerts = dismissed attacks / attacks. Positive class = attack;
  ESCALATE = positive prediction.
- **Secondary:** escalation rate (also re-weighted to each scenario's true attack
  prevalence), precision, recall, F1, false-positive rate, parse-failure rate, forced-
  escalation rate by cause, tokens and seconds per alert (mean, p50, p95).
- Infrastructure failures are re-run (up to 2 attempts). Any remaining are kept as the
  ESCALATE they were in the primary analysis and dropped in a sensitivity analysis.

## 5. Statistical analysis

- 95 % percentile bootstrap CIs, 10,000 resamples, seed `20261205`, resampling alerts;
  scenario-clustered bootstrap as a robustness check.
- **Confirmatory family** (H1, H2), per model: `evidence_sufficient` vs `react`,
  `self_refine`, `cove`, `self_consistency`. Test: exact two-sided McNemar on attack alerts,
  outcome = false dismissal (paired by alert). Correction: Holm-Bonferroni across the whole
  family (5 comparisons in the proposed matrix, section 6), family-wise alpha = 0.05. A hypothesis is
  supported for a model if its comparison is significant after correction **and** the FNR
  difference has the predicted sign.
- H3: same test, `evidence_sufficient_challenger` vs `evidence_sufficient`, separate Holm
  family of one per model.
- No other test is confirmatory. Negative or null results are reported as such.

## 6. Planned matrix and time budget (from dev measurements)

Measured by experiment `e0_dev_timing` (`bb25aa844155a247`, 2 dev alerts x 7 configs x 2
models, 2026-12-05, details in `docs/notes/phase3_dev_timing.md`). Seconds per alert, mean of
the two alerts, on the reference machine **while it was short of memory** (about 200 MB
free, model weights repeatedly paged out):

| config | llama3.2:3b | qwen3:1.7b |
|---|---:|---:|
| direct_prompt | 681 | 76 |
| react | 1,216 | 1,646 |
| self_refine | 637 | 568 |
| cove | 345 | 303 |
| self_consistency | 2,264 | 1,086 |
| evidence_sufficient | 1,836 | 1,474 |
| evidence_sufficient_challenger (extra over the gate) | about 0 to 300 | about 0 to 300 |

The six confirmatory configurations cost about 1.8 h per alert on llama3.2:3b and 1.5 h on
qwen3:1.7b under these conditions. Phase 2 measured `direct_prompt` at about 50 s with free
memory, so these figures are likely 3 to 10 times too high.

**Precondition for the test run (validity, not only time).** Every strategy has a wall-time
budget per alert (`config/strategies.yaml`: react 1,800 s, evidence_sufficient 2,700 s,
self_consistency 5,400 s). Under memory starvation one `react` alert hit it and was forced to
ESCALATE (`forced_cause = budget`), which would bias every strategy towards escalation and
mask false dismissals. Test runs start only after (a) memory is fixed (other apps closed
and/or the Docker VM capped), and (b) a fresh dev timing run shows no `budget` or
`infrastructure` forced causes. Budget-forced escalations in the test run are reported per
configuration.

**Full matrix (not feasible).** 6 configs x 2 models x A = B = 25 (200 alerts): about
650 h at the measured rate.

**Proposed matrix (owner decision).**

- Sample: A = 10 attack and B = 5 benign alerts per test scenario (60 alerts, 40 attacks),
  at most K = 3 alerts per (rule id, label). H1 and H2 concern FNR on attacks, so attacks
  get the larger share. With 40 attacks, a FNR difference of 0.30 vs 0.05 gives about 10
  discordant pairs (exact McNemar p about 0.002), which survives Holm over 5 comparisons.
  With A = 5 it would not.
- Configurations: llama3.2:3b runs all six (H1, H2, H3). qwen3:1.7b runs
  `evidence_sufficient` and `react` only (H1 replication). The confirmatory Holm family is
  therefore 4 (llama3.2:3b) + 1 (qwen3:1.7b) = 5 comparisons. H3 stays a family of one.
- Estimate at the starved rate: about 160 h (6.6 days); with memory fixed, expected 1 to 3
  days. The estimate is re-measured after the memory fix and recorded here before the lock.
- **Re-timing status (2026-12-10): not yet measured.** `experiments/e0r_dev_retiming.yaml`
  (the same 2 dev alerts as E0, prompts v3, so no cache hits) is ready; its estimate from
  the starved E0 rates is 7.4 h. It could not start because `tb env doctor` reported 0.7 to
  1.5 GB usable memory (2.5 GB needed). The latency profile
  (`docs/notes/performance.md`) shows that 99.7 % of investigation time is model turns and
  that the per-token rate of llama3.2:3b was 3 to 6 times better on the one day with free
  memory (2026-12-06). If E0r confirms a factor of 3 or more, the 60-alert matrix fits in
  about 2 days (160 h / 3 = 53 h, about 2.2 days, or 32 h at a factor of 5); at a factor
  below 2.2 it does not fit in 3 days and the fallback below applies. This paragraph is
  replaced by the measured E0r numbers before the lock is written.
- Fallback if that is still too long: llama3.2:3b only (about 107 h starved), with
  qwen3:1.7b moved to exploratory.
- Dev-only, exploratory, after the test run: E3 ablations at limit 10, E5 cost and
  latency. E4 classical baselines are already complete on the dev sample.

## 6a. Test-run procedure (after approval only)

1. `uv run python -m triagebench env doctor` passes (memory, WSL cap, OpenSearch, Ollama).
2. Ingest the test scenarios' telemetry (alerts and labels already exist):
   `uv run python -m triagebench data ingest -s <scenario> --no-alerts` for shaw, wardbeck,
   wheeler and wilson.
3. Build the sample once: `uv run python -m triagebench experiment test-sample
   --confirm-test` (A = 10, B = 5, K = 3, seed 20261205, `ait-event-v1`; refuses to
   overwrite). Record its SHA-256 here.
4. `uv run python -m triagebench experiment estimate --spec experiments/t1_confirmatory.yaml`.
5. `uv run python -m triagebench experiment run --spec experiments/t1_confirmatory.yaml
   --confirm-test` (writes `results/<exp>/test.lock`; resumable).

## 7. What would invalidate the comparison

Editing prompts, checklists, strategy parameters, the sample or the label method after the
test lock is written. The runner refuses such runs unless `--post-hoc` is given, and reports
mark them post-hoc.

## Deviations

None yet.
