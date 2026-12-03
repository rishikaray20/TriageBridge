# 0016. Classical baselines: escalate-all, severity threshold, LightGBM

Date: 2026-12-03. Status: accepted (Phase 2, work package E).

## Context

The LLM strategies need reference points that a SOC already has: escalate everything, a
rule-level cut-off, and a supervised model over alert metadata. They must run through the
same `TriageStrategy` port and write the same ledger, so Phase 3 treats every method alike.
Training and tuning need labels, which must never reach strategies or the SIEM (ADR 0006,
0009). The splits are frozen (ADR 0007): dev = russellmitchell, fox, harrison, santos;
test = shaw, wardbeck, wheeler, wilson. There is no separate train split.

## Decision

**Three strategies** in `application/strategies/classical/`, each writing one `DECISION`
ledger entry per alert (`step=0`, `prompt_template_version="none"`, `data` with the inputs)
and returning a `TriageOutcome` with `steps=0`:

- `escalate_all` (model `none`): always ESCALATE. Recall 1, no workload reduction.
- `severity_threshold` (model `severity-k<k>`): ESCALATE if the Wazuh rule level >= k;
  alerts without a level escalate. `k` is a parameter or `tuned`.
- `gbdt_classifier` (model = the stored model's SHA-256): LightGBM probability of the attack
  class; ESCALATE if score >= threshold. If the SIEM query or the model fails, the outcome
  is a forced ESCALATE with the reason in the ledger.

**Features** (`application/baselines/features.py`, no labels; the same code serves training
and inference): rule id and host as categorical codes over a sorted training vocabulary;
the rule level (NaN if missing); the UTC hour of day; the number of related alerts; and one
0/1 column per rule group. The related-alert count is the number of alerts of the same
scenario on the same host with time in `[t - 60 min, t)`: the alert itself, alerts at the
same instant and anything later are excluded, so no future information is used. At
inference it is `AlertSearch.search_alerts(...).total`; in training it is computed with the
same half-open window over the streamed alerts (integer microseconds, bisection per host).
A unit test checks that both paths give identical vectors. Values seen fewer than 10 times
in training, and values never seen, map to code 0 ("other"), so unseen categories land in a
bucket the model has been trained on rather than relying on LightGBM's undocumented
handling of unseen categories (docs/notes/lightgbm.md). Unseen rule groups are ignored.

**Scenarios.** Train on fox, harrison and santos; validate on russellmitchell, where the
100-alert dev sample lives, so the GBDT is never fit on the scenario that the LLM strategies
are developed on. The test split is never read in Phase 2. `BaselineTrainingService` calls
`SplitGuard.verify()` first and refuses (`TestSplitRefusedError`) any test-split or
unassigned scenario before reading alerts or labels.

**Severity k** is tuned on the same three training scenarios over k = 0..16: maximise the
macro average over scenarios of balanced accuracy (mean of attack recall and benign
specificity); ties go to the lower k, which escalates more and is the safer choice. The
table of every k (macro balanced accuracy, macro attack recall, macro dismissal rate) is
reported and stored with the model.

**Sample weights.** The attack share differs widely (fox 88.8 %, harrison 79.2 %, santos
26.5 %, russellmitchell 18.5 %; docs/labelling.md) and `dirb` floods put hundreds of
thousands of near-identical alerts into fox and harrison. Unweighted, those two scenarios
and one attack step would dominate the loss. Each training scenario therefore gets the same
total weight, split equally between its attack and benign alerts (a single-class scenario
gives its share to that class); weights are scaled to mean 1. This matches the tuning
criterion (macro balanced accuracy) and makes the model learn what separates attacks from
benign alerts within a scenario rather than the scenario mix.

**GBDT threshold: 0.5, fixed.** With class-balanced weights, 0.5 already corresponds to
equal error costs on each class, the same goal as the severity criterion. Tuning the
threshold on the training scenarios would use in-sample scores, which are optimistic for
boosted trees, and tuning it on russellmitchell would remove the only untouched validation
scenario. The threshold is a strategy parameter, so Phase 3 can report sensitivity.

**LightGBM over scikit-learn.** Smart App Control blocks scipy's `_vode` DLL on the
development machine, so scikit-learn cannot be imported natively. LightGBM 4.7 loads and
trains natively. We use only its native API (`lightgbm.train`, `Booster`) with
`deterministic`, `force_row_wise`, a fixed `seed` and `num_threads`, 200 rounds, otherwise
documented defaults (docs/notes/lightgbm.md).

**Persistence by hash, no pickle.** `LightGbmModelStore` writes `<hash>.model.txt`
(`Booster.model_to_string`) and `<hash>.json` (feature names, gain importances, threshold,
feature schema with vocabularies and window, severity tuning table, training summary).
The hash is the SHA-256 of the model text, a NUL byte and the canonical sidecar JSON
without the hash; loading recomputes it and raises `IntegrityError` on any mismatch.
`index.jsonl` records saves in order; `latest` is the last one. The hash is the GBDT
strategy's `model` and appears in every ledger entry. The tuned k travels in the same
sidecar, so both trained baselines are pinned by one hash. Identical data and settings
produce the identical hash.

**Label isolation.** Training lives in `triagebench.evaluation.baselines`, which reads labels
through `GroundTruthRepository` and alerts through `AlertSource` (streamed, `without_raw()`,
compact arrays: about 30 bytes per alert plus a float32 matrix). It hands the trainer only
numbers through the `ClassifierTrainer`/`ClassifierStore` ports (`ports/classifier.py`).
Import-linter forbids `application.strategies`, `application.baselines` and
`adapters.classifier` from importing any ground-truth module or `evaluation`.

## Consequences

- Every baseline is comparable with the LLM strategies run by run and ledger by ledger.
- Training reads about 1.17 M alerts; streaming from OpenSearch dominates (about 1-2 min per
  126 k alerts on this laptop); memory stays well under 1 GB.
- Limitations: the GBDT sees only alert metadata, not telemetry, so it cannot use evidence
  the agents can. Host names are partly scenario-specific (for example `hayes_mail` in
  santos), so on other scenarios such hosts fall into "other". The hour of day may pick up
  the simulation's schedule rather than attacker behaviour; Phase 3 should report an
  ablation without it. Three training scenarios are few, and two share the same `dirb`
  pattern, so validation on one scenario has wide uncertainty. The severity baseline ignores
  rule semantics by design.
