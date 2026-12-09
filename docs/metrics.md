# Metrics and statistics

How every number in a TriageBench report is computed (ADR 0020), with a worked example per
metric and test so any value can be checked by hand. Code: `src/triagebench/evaluation/`.
Each worked example below is also a unit test in `tests/unit/evaluation/`.

## Scored decisions

`EvaluationService` takes the decision records of one experiment, keeps the **latest
attempt** per (config, alert) (`latest_attempts`), and joins each with its ground-truth label
(primary method `ait-event-v1`, sensitivity `ait-time-v1`). A decided alert without a label
is an error, never skipped.

**Positive class = attack. A decision is positive when it is ESCALATE.**

| | ESCALATE | DISMISS |
|---|---|---|
| attack | TP | FN (*false dismissal*) |
| benign | FP | TN |

### Infrastructure-forced decisions (ADR 0017, 0020)

Infrastructure failures (model server errors, timeouts) are re-run by the runner. Any left
after the last attempt are **kept as the ESCALATE they were** in the primary analysis
(conservative for FNR) and counted (`infrastructure_forced`, `forced_by_cause`). The
sensitivity analysis (`EvaluationOptions(drop_infrastructure=True)`) removes them from the
metrics, the intervals and the pairing; `dropped_infrastructure` says how many.

### System-forced decisions (issue 1, ADR 0021)

A forced ESCALATE can never be a false dismissal, so a budget or server failure makes a
strategy look safer than it is. `SYSTEM_FORCED_CAUSES` = {`budget`, `infrastructure`
(model server), `parse`, `internal`}: escalations the strategy did not decide. Every
configuration reports its metrics twice: `metrics` (all decisions, primary) and
`excluding_system_forced` (those decisions removed, with their own bootstrap intervals).
Gate, challenger, tie and no-valid-vote escalations are the strategy's own logic and stay
in both. `system_forced` counts the removed decisions.

Worked example (`tests/unit/evaluation/test_service.py`): attacks x1 (budget-forced
ESCALATE) and x2 (DISMISS); benign x3 (gate-forced ESCALATE) and x4 (DISMISS).
All decisions: FN = 1 (x2) of 2 attacks, FNR = 1 / 2. Excluding x1: n = 3, FN = 1 of
1 attack, FNR = 1 / 1 = 1.0; escalation rate = 1 (x3) / 3. The budget-forced escalation
had halved the FNR.

## Rate metrics

Worked example (`test_hand_computed_fixture`): TP = 6, FN = 2, FP = 3, TN = 9, so
n = 20, attacks = 8, benign = 12, escalated = 9.

| Metric | Formula | Example | Undefined (None) when |
|---|---|---|---|
| **FNR (primary)** | FN / (TP + FN) | 2 / 8 = 0.25 | no attack alerts |
| Recall | TP / (TP + FN) = 1 - FNR | 6 / 8 = 0.75 | no attack alerts |
| Precision | TP / (TP + FP) | 6 / 9 = 0.6667 | nothing escalated |
| F1 | 2TP / (2TP + FP + FN) | 12 / 17 = 0.7059 | no attack and nothing escalated |
| FPR | FP / (FP + TN) | 3 / 12 = 0.25 | no benign alerts |
| Escalation rate (analyst workload) | (TP + FP) / n | 9 / 20 = 0.45 | no alerts |
| Parse-failure rate | alerts with >= 1 invalid model reply / n | see below | no alerts |

F1 uses the count form, which equals the harmonic mean 2PR / (P + R) whenever P and R are
both defined (here 2 x 0.6667 x 0.75 / 1.4167 = 0.7059). With attacks but nothing escalated,
precision is undefined but F1 = 0 (all attacks missed).

**Empty denominators.** Every metric whose denominator is zero is `None` in Python and
`null` in JSON: never NaN, never an exception. Inside the vectorised bootstrap the same
metric is NaN and that resample is left out (below).

**Parse-failure rate.** `DecisionRecord.parse_failures` counts invalid decision replies of
one alert; an alert counts as a parse failure if that count is at least 1 (even when the
repair retry then succeeded). Example (`test_summarise_counts_cost_parse_and_infrastructure`):
1 of 4 alerts -> 0.25. Forced escalations by cause (`parse`, `gate`, `budget`, ...) are
reported separately in `forced_by_cause`.

## Cost per alert: tokens and seconds

Tokens = prompt + completion tokens of the alert; seconds = `DecisionRecord.seconds`.
Reported as mean, p50 and p95; `None` for an empty group.

Percentiles use linear interpolation between order statistics (numpy's default
`method="linear"`, Hyndman and Fan type 7): with sorted values x[0..n-1], h = (n - 1) q and
Q(q) = x[floor(h)] + (h - floor(h)) (x[floor(h) + 1] - x[floor(h)]).

Example: values 10, 20, 30, 40, 100. Mean = 200 / 5 = 40. p50: h = 4 x 0.5 = 2 -> 30.
p95: h = 4 x 0.95 = 3.8 -> 40 + 0.8 x (100 - 40) = 88.

## Bootstrap confidence intervals

95 % percentile intervals, **10,000 resamples**, fixed seed (pre-registered: `20261205`),
`numpy.random.default_rng(seed)`. Intervals are given for the rate metrics above.

**Alert level.** A rate metric depends on an alert only through its category: cell (TP, FN,
FP, TN) x parse failure (yes/no), 8 categories. Drawing n alerts with replacement and
counting categories is exactly a multinomial draw `Multinomial(n, observed shares)`, so each
resample is drawn as 8 counts (`Generator.multinomial`) instead of n indices. This is the
standard non-parametric bootstrap, just computed without materialising indices; 10,000
resamples over any number of alerts take milliseconds.

**Percentile interval.** For each metric, compute it on every resample, drop resamples where
it is undefined (for example a resample with no attack alert has no FNR), and take the
2.5th and 97.5th percentiles (type 7, as above) of the rest. `valid_resamples` reports how
many were used. Example: if the resampled values were 0, 1, ..., 100 (101 values), the
interval is h = 100 x 0.025 = 2.5 -> 2.5 and h = 100 x 0.975 = 97.5 -> 97.5. If the point
estimate is undefined, so is the interval (`None`).

**Scenario-clustered bootstrap (robustness check).** Alerts within a scenario are
correlated, so we also resample **scenarios** with replacement (S draws from S scenarios),
then alerts within each drawn scenario. A scenario drawn k times contributes k independent
resamples of its n_s alerts, whose summed counts are `Multinomial(k x n_s, shares_s)`. The
resample size therefore varies. Example (`test_cluster_bootstrap_is_wider_when_scenarios_differ`):
scenarios "calm" (FNR 5 / 50) and "hard" (FNR 40 / 50); one resample in four draws "calm"
twice (FNR near 0.1) and one in four "hard" twice (near 0.8), so the clustered interval spans
roughly 0.1 to 0.8 while the alert-level interval around 45 / 100 is much narrower. With
only four test scenarios the clustered interval is coarse (there are only 35 distinct
multisets of 4 scenarios); it is a robustness check, not the primary interval.

Each call creates a fresh generator with the configured seed, so a configuration's
interval depends only on its own decisions and the settings (same seed -> identical
interval, `test_same_seed_gives_identical_intervals`).

## Paired comparisons: exact McNemar test

Two configurations A and B are paired on the alerts both decided. For each pair the outcome
of each configuration is a success or a failure; the 2 x 2 table is

| | B success | B failure |
|---|---|---|
| **A success** | both | only_a (= b) |
| **A failure** | only_b (= c) | neither |

Under H0 (equal success probability) a discordant pair falls either way with probability
1/2, so b ~ Binomial(b + c, 1/2). Exact two-sided p-value:

p = min(1, 2 x sum_{i=0}^{min(b,c)} C(b + c, i) / 2^(b + c)),

computed with `math.comb` in exact integer arithmetic and one final correctly rounded
division. With no discordant pairs, p = 1.

Examples: b = 5, c = 0: 2 x 1 / 32 = 0.0625. b = 2, c = 8: 2 x (1 + 10 + 45) / 1024 =
0.109375 (same for b = 8, c = 2). b = 3, c = 3: 2 x (1 + 6 + 15 + 20) / 64 = 1.3125 -> 1.

### Which pairing answers which question

| Pairing (`PairingMode`) | Alerts | Success | Question |
|---|---|---|---|
| `false_dismissal` | attack alerts only | escalated | Do A and B differ in **FNR**? (confirmatory, H1-H3) |
| `correctness` | all paired alerts | decision matches label | Do A and B differ in accuracy? (exploratory) |

On attack alerts the discordant pairs are exactly the attacks one configuration dismissed
and the other escalated, so `false_dismissal` tests the primary metric. `success_a` /
`success_b` in the table are recall (false dismissal) or accuracy (correctness) on the
paired alerts. The pre-registration also requires the FNR difference to have the predicted
sign; compare `success_a` and `success_b`.

Example (`test_comparisons_by_hand`): attacks x1, x2, y1; A escalates all three, B only x2:
both = 1, b = 2, c = 0, p = 2 x 1 / 4 = 0.5.

## Holm-Bonferroni correction

Within one **family** (`ComparisonRequest.family`, e.g. the confirmatory H1/H2 family per
the pre-registration), with m raw p-values sorted p_(1) <= ... <= p_(m):

adjusted p_(i) = max over j <= i of min(1, (m - j + 1) x p_(j)).

A comparison is significant at family-wise level alpha when its adjusted p <= alpha.
Families are adjusted separately; a family of one is unadjusted.

Example (`test_holm_by_hand`): raw (0.01, 0.04, 0.03, 0.005). Sorted: 0.005 x 4 = 0.02;
0.01 x 3 = 0.03; 0.03 x 2 = 0.06; 0.04 x 1 = 0.04 -> max(0.06, 0.04) = 0.06. Adjusted in
input order: (0.03, 0.06, 0.06, 0.02).

## Prevalence re-weighting (ADR 0019)

The stratified test sample fixes the attack share per scenario, so escalation rate and
precision are also reported re-weighted to each scenario's true prevalence pi_s. Within
scenario s, TPR_s = TP_s / A_s and FPR_s = FP_s / B_s (A_s, B_s = sampled attack and benign
alerts). With scenario weights w_s (default 1 each; pass alert counts to weight by volume):

- escalation rate = sum_s w_s (pi_s TPR_s + (1 - pi_s) FPR_s) / sum_s w_s
- precision = sum_s w_s pi_s TPR_s / sum_s w_s (pi_s TPR_s + (1 - pi_s) FPR_s)

Equivalently, each sampled attack of s has weight w_s pi_s / A_s and each benign alert
w_s (1 - pi_s) / B_s. Undefined (`None`) if a scenario with pi_s > 0 has no sampled attack,
or with pi_s < 1 has no sampled benign alert; precision is `None` if nothing is escalated.
FNR, recall and FPR are conditional on the label and need no re-weighting.

Example (`test_equal_scenario_weights_by_hand`): s1: 4 attacks (3 escalated), 4 benign (1
escalated), pi = 0.1 -> TPR 0.75, FPR 0.25, rate 0.1 x 0.75 + 0.9 x 0.25 = 0.3 (attack part
0.075). s2: 2 attacks (2 escalated), 2 benign (0), pi = 0.5 -> rate 0.5 (attack part 0.5).
Equal weights: escalation rate (0.3 + 0.5) / 2 = 0.4; precision (0.075 + 0.5) / 0.8 =
0.71875. Weights 3 : 1: (0.9 + 0.5) / 4 = 0.35 and (0.225 + 0.5) / 1.4 = 0.5179.

## Breakdowns

`breakdown(decisions, key)` summarises any grouping, optionally with alert-level intervals.

- **Scenario**: reported for every configuration, with the **macro average** = unweighted
  mean over scenarios where the metric is defined. Example: FNR 1/2 in s1 and 1/1 in s2 ->
  macro 0.75, while the pooled FNR is 2/3.
- **Rule group**: from alert metadata `alert id -> rule groups`; an alert counts once in each
  of its groups (`(none)` without groups, `(unknown)` without metadata).
- **Attack step**: from `GroundTruthLabel.attack_step` (`ait-event-v1`: the authors'
  `event_label`, e.g. `dirb`; `ait-time-v1`: the phase name); an optional `alert id -> step`
  mapping overrides it. Benign alerts form `(benign)`.
- **Model size band**: from an injected `model -> band` mapping (`(unknown)` if unmapped);
  decisions of all configurations on models of a band are pooled.

## Error analysis: false dismissals

`FalseDismissalAnalyzer` (reading ledgers through the `LedgerReader` port) lists every
attack alert whose decision is DISMISS, with the ledger excerpt (all entries of the record's
run for that alert), the last gate result, and the **misread tool result**, defined
operationally as:

1. the first cited step (evidence or benign evidence, lowest step number) whose status is
   `empty_no_coverage`, `error` or `unsupported` (a result that is not evidence);
2. otherwise the first step cited as benign evidence (the result read as proof of benign
   activity);
3. otherwise the first tool step (nothing usable was cited);
4. otherwise none.

Only tool calls that ran (status not `skipped`) count, and for self-consistency only those
of the same sample as the DECISION entry. A missing or unreadable ledger is reported in the
item, never raised. `render_false_dismissals` returns the Markdown for
`results/<exp>/false_dismissals.md`; `TextFileWriter` writes it.

## Stratified test sample (ADR 0019)

`TestSampleBuilder` draws, per scenario and label class, the requested number of alerts with
at most K per (rule id, label): it walks a seeded permutation of the class's alerts (sorted
by rule id, alert id; generator `default_rng([seed, h(scenario), h(class)])`, h = first 8
bytes of SHA-256) and takes each alert whose stratum holds fewer than K. Slots a small or
full stratum cannot fill go to the next alerts of the permutation (deterministic
redistribution); in expectation strata are represented in proportion to size, truncated at
K. If a class has fewer eligible alerts than requested, all are taken and a `Shortfall` is
reported (the other class never fills it). The pairs are then sorted and put in a seeded
random order so the run order reveals nothing about labels. The document is
`{"name", "seed", "method", "alerts": [{"scenario", "alert_id"}]}`, ids only.
