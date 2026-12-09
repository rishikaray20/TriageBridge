# 0023. Gate diagnosis fixes: calibrated quiet tolerance, anchored windows, checklist v2

Date: 2026-12-09. Status: accepted (final build, Step 3). Evidence:
`docs/notes/gate_diagnosis.md`, `docs/notes/coverage_calibration.md`.

## Context

`evidence_sufficient` escalated every pilot alert. The ledgers show that the model proposed
DISMISS on every benign alert and the gate refused, for reasons partly outside the model's
control. A model-free check over all 100 dev-sample alerts found the coverage requirement
unsatisfiable for 17 alerts with any window, and for most Apache alerts with the default
window, while the hosts were logging throughout.

## Decision

1. **Quiet tolerance for request-driven sources** (`coverage.quiet_tolerance_minutes`):
   apache.access 20 h, mail.syslog 20 h, apache.error 24 h, the longest quiet runs observed
   on dev telemetry (no labels), rounded up. A quiet run no longer than the tolerance is
   not a gap. Continuous sources keep the 60-minute bucket rule; a source with no event in
   the window is never covered. The same inspector serves `check_coverage` and the
   coverage status of empty search results, so both agree.
2. **Anchored window.** The coverage requirement accepts a window with
   `start <= alert time <= end`. Models ask for coverage "up to the alert" with
   `end = alert time`; the half-open `[start, end)` check excluded exactly that.
3. **Actionable message.** The coverage message names host, `start` and `end` (alert time
   -/+ 1 h, inside the tool horizon) and the sources in the tools' syntax.
4. **Checklist version 2.** Entries unchanged; the version marks the changed gate
   semantics (this ADR and ADR 0022), so version-1 results are not mixed with version-2
   results.

## Not changed, deliberately

The four requirements, the checklist entries, the single extra round, the positive-
evidence rule (no address classes, no absence of bad signs), ESCALATE never gated. The fixes
remove impossibilities; they do not lower what a DISMISS must show.

## Consequences

- An outage of a request-driven log shorter than its tolerance is not detected (the hourly
  rule could not distinguish it from a quiet night either).
- The tolerances are calibrated on one dev scenario; the test scenarios may have longer
  quiet runs (more alerts would then be escalated, never more dismissed: conservative).
- Dev timings and decisions must be re-measured (Step 6).
