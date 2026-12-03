# 0012. Tool time horizon: 24 h back, 1 h ahead, clamped

Date: 2026-12-03. Status: accepted.

## Context

Investigation tools query the SIEM around the alert under triage. The whole scenario
(4-6 days) is indexed, so with no limit an agent could read events from hours or days after
the alert, including later attack steps. An analyst triaging live cannot do that: at triage
time those events do not exist yet. Unlimited look-ahead would inflate detection results and
make them meaningless for the deployment question the paper asks.

## Decision

- Every tool works inside `InvestigationContext.window`: from `look_back` before the alert
  time to `look_ahead` after it (`domain/investigation.py`, `TimeHorizon`).
- Defaults: 24 h look-back, 1 h look-ahead. The 1 h look-ahead approximates the delay between
  an alert firing and an analyst picking it up from the queue, during which follow-up events
  are already in the SIEM. The 24 h look-back covers the usual "what happened on this host
  today" view and keeps queries cheap.
- Configurable through `investigation.look_back_hours` and `investigation.look_ahead_hours`
  (`config/default.yaml`, or `TB_INVESTIGATION__LOOK_BACK_HOURS` etc.). Look-ahead may be 0.
- Requests are **clamped, not rejected**. Each tool accepts optional `start`/`end` (ISO 8601;
  a time without a zone is read as UTC, ADR 0010). Missing bounds default to the horizon; a
  request is intersected with the horizon; a request entirely outside it (for example only
  in the future) falls back to the whole horizon. The clamped window is echoed in every
  `ToolResult` (`query_echo.start/end`, `window`), so the model and the ledger see what was
  actually searched.
- Clamping lives in one place (`InvestigationContext.clamp`, called by
  `application/tools/base.py` for every tool), and the tool contract suite
  (`tests/contracts/tools.py`) checks that every tool's result window lies inside the
  horizon, including requests far in the past or future.

## Alternatives

- **Reject out-of-horizon requests** with an error. Small models often guess times badly;
  rejection wastes their limited tool budget on retries and turns time slips into ERROR
  steps. Clamping keeps the call useful and the echo tells the model what happened.
- **Look-back only (no look-ahead).** Stricter, but unrealistic: by the time an analyst opens
  an alert, the next minutes of logs exist. It is available as `look_ahead_hours: 0`.
- **Scenario-wide access.** Rejected: it leaks the future of the attack.

## Consequences

- The horizon is an experimental parameter. Phase 3 can run a sensitivity analysis (for
  example look-ahead 0 / 1 / 4 h, look-back 6 / 24 / 72 h) without code changes.
- Near the start of a scenario the look-back reaches before the first logged event; coverage
  then reports a gap for that period, correctly, because no data exists there.
- Tools never see beyond the horizon, but the alert index and telemetry still hold the whole
  scenario; the guarantee rests on the tools, which are the agents' only access path.
