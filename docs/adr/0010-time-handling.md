# 0010. Timestamps are tz-aware UTC everywhere

Date: 2026-12-02. Status: accepted.

## Context

AIT logs mix formats: ISO 8601 with offsets, epoch seconds (audit, AMiner), and syslog
timestamps with no year and no zone. The dataset's `labels.csv` and the authors' code treat
all times as UTC, and Wazuh `@timestamp` values equal the event time in UTC (verified on all
41,488 russellmitchell Wazuh alerts; see `docs/notes/dataset_formats.md`).

## Decision

- Every `datetime` in the domain is tz-aware UTC; domain objects reject naive values.
- Parsers convert at the edge. Syslog timestamps without a year are interpreted as UTC and
  take the year that places them inside the scenario's simulation window (handles New Year
  rollover).
- Epoch seconds are converted with `datetime.fromtimestamp(value, tz=UTC)`.
- OpenSearch stores `@timestamp` as `date` (UTC).

The per-format table is in `docs/notes/field_mapping.md`.

## Consequences

Queries and labels have no local-time ambiguity; the cost is explicit year inference for
syslog formats.
