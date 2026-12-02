# 0003. Use the no-pcaps AIT-LDS archives, start with russellmitchell

Date: 2026-12-02. Status: accepted.

## Context

The prompt names AIT-LDSv2 (V2.0). Zenodo's concept record 10.5281/zenodo.5789063 now has a
V2.1 (record 19483937, published 2026-04-09). It contains the same eight full archives as
V2.0, with identical MD5 checksums, plus `<scenario>_no-pcaps.zip` variants. Full archives
are 7-27 GB each (131 GB in total); no-pcaps archives are 0.5-1.3 GB each (6.4 GB in total).
AIT-ADS was generated from logs, Phase 1 ingests logs rather than packet captures, and the
laptop has 7.7 GB RAM.

## Decision

- Download `<scenario>_no-pcaps.zip` from V2.1 by default. The full archive can be selected
  per scenario in config.
- Cite the dataset by its concept DOI and record the exact version DOI used.
- Start with russellmitchell: the smallest archive (522 MB) and the smallest alert set
  (45,544 alerts).
- Refuse to download more than 10 GB in total without an explicit flag (prompt requirement).

## Consequences

Packet captures are unavailable to agents; Suricata alerts and Suricata logs (`eve.json`)
are still available. Event labels for Suricata alerts depend on AIT-NDS netflows, which the
dataset authors already resolved in their published label CSV (ADR 0006).
