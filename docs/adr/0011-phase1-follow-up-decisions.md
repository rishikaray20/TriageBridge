# 0011. Decisions on the Phase 1 open questions

Date: 2026-12-02. Status: accepted (taken by the implementer on the owner's delegation;
revisit at the start of Phase 2).

## Context

The Phase 1 report raised six open questions. The project owner asked the implementer to
decide.

## Decisions

1. **Alerts of all eight scenarios are loaded and labelled; telemetry only for
   russellmitchell.** The remaining no-pcaps archives (about 5.9 GB, 6.5 GB in total with
   Phase 1) were downloaded within the 10 GB budget. Alerts and labels make the data report
   cover the whole benchmark. Telemetry ingestion takes about two hours per scenario on this
   laptop and is only needed where agents run: russellmitchell (dev sample) now, the test
   scenarios before Phase 3 (`tb data ingest -s <scenario> --no-alerts`).
2. **AMiner alerts stay out of the SIEM** (ADR 0005 unchanged). They have no native ids or
   rule ids and are anomaly scores rather than SOC-style alerts. One config line adds them.
3. **Coverage bucket stays at 60 minutes** for Phase 2 development. Smaller buckets are
   stricter (more `EMPTY_NO_COVERAGE`), but sparse sources such as `auth.log` naturally go
   quiet for hours, so a small bucket would make almost every empty search inconclusive.
   Phase 3 reports a sensitivity analysis over the bucket size (for example 15, 60 and
   240 minutes), which the setting `coverage.bucket_minutes` already supports.
4. **Splits stay as frozen** (ADR 0007, hash `246b63f4...`).
5. **Phase 2 model size.** This machine (7.7 GB RAM, no GPU) cannot run 14B models, and a
   7-8B 4-bit model leaves almost no memory next to OpenSearch. Phase 2 develops against
   small models (about 3-4B) with OpenSearch at a 512 MB-1 GB heap, and treats 7-14B runs as
   a separate step on a machine with at least 16 GB RAM. Concrete model tags are chosen and
   verified in Phase 2.
6. **Memory bounds.** The largest scenario has 625,303 Wazuh alerts (about 4 GB in memory
   with raw payloads). Alert loading now streams, and label building, reporting and split
   freezing keep alerts without their raw payload (`Alert.without_raw()`).

## Not decided here

- The software citation's author list (`CITATION.cff` has a placeholder).
- Whether and where to publish the repository (no remote is configured).
