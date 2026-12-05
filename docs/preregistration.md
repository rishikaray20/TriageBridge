# Pre-registration: TriageBench-Local test-split evaluation

Status: **DRAFT, awaiting owner approval** (stop point 1). Written 2026-12-05 before any
test-split alert was triaged. After approval this file is frozen; any later change goes to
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
  redistribution when a stratum is short. Proposed: A = B = TBD, K = TBD (see section 6).
  The sample file and its SHA-256 are recorded in the test lock.
- Classical baselines are additionally scored on all test alerts (secondary, descriptive).

## 3. Configurations (frozen at approval)

Prompts v2 (ADR 0017), `config/checklists.yaml` version 1, `config/strategies.yaml` at the
approved commit, lenient arguments on, `num_ctx` 8192, temperature 0 (self-consistency 0.7,
seeds 101/202/303), seed 0. Models: TBD (section 6). All tuning happened on dev scenarios.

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
  family (4 comparisons x number of models), family-wise alpha = 0.05. A hypothesis is
  supported for a model if its comparison is significant after correction **and** the FNR
  difference has the predicted sign.
- H3: same test, `evidence_sufficient_challenger` vs `evidence_sufficient`, separate Holm
  family of one per model.
- No other test is confirmatory. Negative or null results are reported as such.

## 6. Planned matrix and time budget (to be completed from dev measurements)

TBD after the Phase 3 dev runs: measured seconds per alert per configuration and model on
the reference machine (`docs/ENVIRONMENT.md`), total hours, and the reduced matrix proposed
if the full one exceeds the available time.

## 7. What would invalidate the comparison

Editing prompts, checklists, strategy parameters, the sample or the label method after the
test lock is written. The runner refuses such runs unless `--post-hoc` is given, and reports
mark them post-hoc.

## Deviations

None yet.
