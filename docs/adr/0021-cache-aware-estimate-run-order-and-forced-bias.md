# 0021. Cache-aware estimate, alert-major run order, system-forced decisions

Date: 2026-12-09. Status: accepted (final build, Step 2, issues 1, 5 and 6).

## Context

- **Issue 5.** `tb experiment estimate` multiplied every remaining pair by the mean measured
  seconds. Pairs whose requests are already in the response cache replay in seconds, and
  cached records (0 to 5 s) pulled the measured means down. E0b was estimated at 4.2 h and
  took 36 min.
- **Issue 6.** The queue was model -> config -> alert. Within a model, all alerts of one
  config ran before the next config, so an interrupted run left configs with no data on
  later alerts, and consecutive requests rarely shared a prompt prefix.
- **Issue 1.** A forced ESCALATE (budget, model server, parse failure) cannot be a false
  dismissal. Under memory starvation such escalations made strategies look safer.

## Decision

1. **Response fingerprint.** `EnvironmentCapture.response_fingerprint(model)` hashes the
   prompt templates, config files and model digest. The probe adds a `toolset` hash
   (`ToolRegistry.fingerprint()`: names, descriptions and argument schemas) to
   `config_hashes`, because tool descriptions live in code and are part of every request.
   The git SHA is excluded: most commits do not change requests.
2. **`CacheForecast`** (`application/experiments/forecast.py`): a pending pair is cached when
   some experiment holds a completed record of the same `config_id` and alert from a run
   whose fingerprint equals the current one. Cached pairs cost
   `CACHED_SECONDS_PER_ALERT` = 5 s (E0b replays took 0.2 to 4.6 s). Measured means use
   only live records (over 5 s). The CLI prints cached and live counts per config.
   Limitation: experiment flags (strict arguments) are not in the fingerprint.
3. **Run order**: model blocks in first-use order (each model loads once, with
   `OLLAMA_MAX_LOADED_MODELS=1`); within a model, alert-major: every config on alert 1,
   then alert 2, configs in spec order. Requests for one alert run back to back and share
   the system prompt and alert block, which the server can reuse from its prompt cache,
   and an interrupted run leaves complete pairs for the paired analysis. Resume is
   unchanged: pending pairs are still decided per pair from the latest attempts.
4. **System-forced decisions.** `SYSTEM_FORCED_CAUSES` = budget, infrastructure ("server"),
   parse, internal. Every configuration reports metrics with and without them
   (`excluding_system_forced`, with bootstrap intervals); the false-dismissal report lists
   attack alerts whose ESCALATE was system-forced ("Forced decisions on attacks"). The
   existing `ForcedCause` values are kept (renaming would invalidate stored records):
   the brief's "server" is `infrastructure`, its "gate" is `gate`.

## Consequences

- Estimates are honest about replays; changing any prompt, config, tool description or
  model digest correctly turns cached pairs back into live ones.
- Paired comparisons can use partially finished runs without losing whole configs.
- A strategy can no longer gain safety from timeouts unnoticed: both numbers are reported.
