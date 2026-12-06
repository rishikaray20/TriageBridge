# Phase 3 dev pilot: evidence gate vs react (E0b)

Owner request on 2026-12-06: a time-boxed (about 90 minutes) dev run instead of a test-split
run. Spec `experiments/e0b_dev_gate_pilot.yaml`, experiment `da657d640d8cdcd9`, llama3.2:3b,
first 4 dev-sample alerts (2 attacks, 2 benign), dev split only. Exploratory: **n = 4 supports
no claim.** Metrics and the false-dismissal report: `results/da657d640d8cdcd9/`.

## Result

| config | FNR | escalation rate | F1 |
|---|---|---|---|
| evidence_sufficient | 0.00 (0 of 2 attacks dismissed) | 1.00 | 0.67 |
| react | 1.00 (2 of 2 attacks dismissed) | 0.00 | 0.00 |

Exact McNemar on false dismissals: 2 discordant pairs, both favouring the gate, p = 0.50.

## Per alert

| alert | label (attack step) | evidence_sufficient | react |
|---|---|---|---|
| 1685988653.6730256 | attack (service_scan) | ESCALATE, forced by the gate after the extra round | DISMISS |
| 1685988725.12088683 | attack (wpscan) | ESCALATE (not forced) | DISMISS |
| 1685988653.6762396 | benign | ESCALATE | DISMISS |
| 1686021096.2401646 | benign | ESCALATE | DISMISS |

## Observations

- react's two false dismissals (`false_dismissals.md`): on the service scan it cited an
  `enrich_entity` call that returned `empty_no_coverage` as benign evidence ("private IP
  addresses of the same host, likely a test environment"); on the WordPress scan it called
  WPScan an "expected user". Both are the failure mode the gate targets: dismissing without
  verified evidence.
- The gate avoided both, at the cost of escalating everything: in this pilot it is
  indistinguishable from `escalate_all`. Whether it can dismiss benign alerts at a useful
  rate is the open question for E2 and the test run (H4).
- The responses for the first 2 alerts came from the E0 cache, and react reused the gate
  run's investigation turns (react times show 0 s). Timings here are not cost estimates.
- A 6-alert extension (experiment `3862ca214136b8ef`) was stopped at the time box after 5
  gate decisions and no react decisions; its partial records stay in the store and are not
  reported.
