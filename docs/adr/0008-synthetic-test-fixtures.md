# 0008. Synthesised test fixtures

Date: 2026-12-02. Status: accepted.

## Context

AIT-LDS is licensed CC-BY-NC-SA-4.0. Committing excerpts would put share-alike,
non-commercial material inside an Apache-2.0 repository. AIT-ADS is CC-BY-4.0, which permits
excerpts with attribution.

## Decision

All committed test fixtures are synthesised by hand to mirror the verified formats: the same
structure and field names, but invented hosts, addresses and messages.
`docs/notes/dataset_formats.md` shows short attributed real examples for documentation; no
file under `tests/` contains dataset lines.

## Consequences

Unit tests check parsers against the formats, not the data. Tests against real data run
only where the data has been downloaded (`slow` marker).
