# 0007. Splits by scenario and a stratified dev sample

Date: 2026-12-02. Status: accepted.

## Context

Alerts within a scenario are strongly correlated: the same attack chain, hosts and repeated
rules. A random alert split would leak scenario-specific patterns into the test set.

## Decision

`config/splits.yaml` assigns whole scenarios:

- dev: russellmitchell, fox, harrison, santos (prompt iteration and debugging)
- test: shaw, wardbeck, wheeler, wilson (held out)

Each split mixes low and high scan volume. The test split contains both scenarios with
documented attack variations (shaw: exfiltration not visible in DNS logs; wheeler: no
password cracking), which makes it a harder generalisation check.

The dev sample is 100 alerts drawn only from russellmitchell, the first ingested scenario,
so loading other dev scenarios later cannot change it. It is stratified by label (50 attack,
50 benign) and round-robins over rule ids inside each stratum so that rare rules appear.
Sampling uses a fixed seed and the primary label method.

`tb splits freeze` writes `config/splits.manifest.json` (scenario lists, dev-sample alert
ids, label method, seed) and records its SHA-256 in `config/splits.lock`. Later phases call
`SplitGuard`, which refuses to run if the manifest no longer matches the lock, unless an
explicit `--allow-split-change` flag is given.

## Consequences

Stratifying the sample uses ground truth, so freezing runs only in the data-building path.
The manifest contains alert ids, never labels.
