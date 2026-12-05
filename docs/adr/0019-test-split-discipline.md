# 0019. Test-split discipline: pre-registration, stratified test sample, lock file

Date: 2026-12-05. Status: accepted (Phase 3).

## Context

The test scenarios (shaw, wardbeck, wheeler, wilson) hold 1.39 M alerts with attack shares
from 5.9 % to 69.4 %, dominated by a few high-volume rules. LLM strategies take minutes per
alert here, so they cannot run on all test alerts. Tuning on test results, or quietly
changing prompts or checklists after seeing them, would invalidate the comparison.

## Decision

1. **All tuning on dev only** (prompts, checklists, thresholds, budgets, GBDT, severity k).
2. **Pre-registration first**: `docs/preregistration.md` fixes hypotheses, the primary metric
   (false-negative rate on attack alerts), secondary metrics, the exact comparisons, tests
   and the multiple-comparison correction before any test-split run. Changes afterwards are
   listed in a dated deviations section and reported.
3. **Stratified test sample**, built once by a label-aware builder in `evaluation` after the
   owner approves the pre-registration: per test scenario a fixed number of attack and
   benign alerts, drawn with a fixed seed, at most a fixed number per (rule id, label) so
   floods of one rule do not dominate. The file holds `(scenario, alert id)` pairs only.
   Because sampling fixes the attack share, rates conditional on the label (FNR, FPR) are
   unbiased; escalation rate and precision are also reported re-weighted to each scenario's
   true prevalence.
4. **Test runs require `--confirm-test`** and write `results/<experiment>/test.lock` with the
   git SHA, the environment's reproducibility key (prompt hashes, config hashes, model
   digests, lock file, split hash) and the sample hash. A later run whose key differs from
   the lock is refused unless `--post-hoc` is given, and every report built from it marks
   the results as post-hoc.

## Consequences

- Test results answer the pre-registered questions; anything else is labelled exploratory.
- Classical baselines can additionally be scored on all test alerts (they are cheap); the
  primary comparison still uses the shared sample so all methods see the same alerts.
