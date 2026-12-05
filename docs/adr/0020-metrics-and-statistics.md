# 0020. Metrics and statistics

Date: 2026-12-05. Status: accepted (Phase 3).

## Decision

- Positive class = attack; a decision is "positive" when it is ESCALATE. Primary metric:
  false-negative rate on attack alerts (attacks dismissed / attacks). Secondary: escalation
  rate, precision, recall, F1, false-positive rate, parse-failure rate, tokens and seconds
  per alert (mean, p50, p95).
- Infrastructure-forced decisions are re-run (ADR 0017); any left are reported as their
  own count and, in the primary analysis, kept as the ESCALATE they were (conservative for
  FNR); a sensitivity analysis drops them.
- **Uncertainty**: 95 % percentile bootstrap intervals, 10,000 resamples with a fixed seed,
  resampling alerts; a scenario-clustered bootstrap (resample scenarios, then alerts within
  them) as a robustness check because alerts within a scenario are correlated.
- **Paired comparisons**: exact two-sided McNemar test (binomial on discordant pairs,
  computed with `math.comb`) between configurations on the same alerts; Holm-Bonferroni
  across the pre-registered family.
- Pure functions in `evaluation/` (numpy only; scipy cannot load on the reference
  machine). Every metric has a hand-computed fixture and property tests (hypothesis), and
  `docs/metrics.md` gives the formula and a worked example for each.
