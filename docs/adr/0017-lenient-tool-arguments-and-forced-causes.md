# 0017. Lenient tool arguments, prompt v2 and forced-escalation causes

Date: 2026-12-05. Status: accepted (Phase 2 follow-up, owner-approved).

## Context

The Phase 2 dev-sample runs (`docs/notes/phase2_dev_runs.md`, n = 20, llama3.2:3b) showed
that most tool calls failed for reasons unrelated to triage reasoning:

- `prompts/common/alert.v1.j2` rendered `host: mail (172.19.130.4)` and the model copied the
  whole string into `host`, which matched no host (EMPTY_NO_COVERAGE).
- List arguments arrived as JSON strings (`"sources": "[\"mail.syslog\"]"`), and argument
  names were invented (`enrich_entity` with `id`/`type` instead of `entity`).
- Ten forced ESCALATEs were 600 s read timeouts from the model server under memory
  pressure, indistinguishable in the outcome from gate-forced escalations.

## Decision

1. **Prompts v2** (new files; v1 stays for reproducibility): `common/alert.v2` puts `host`
   and `host_ip` on separate lines; `react/system.v2` states the argument conventions
   (host without IP, JSON arrays, schema-only names, omit `sources` to check all, an
   `enrich_entity` example); `common/tool_result.v2` shows any argument repairs to the
   model. The renderer picks the latest version, so every LLM strategy uses v2 and the
   ledger records `@v2`.
2. **`ArgumentNormalizer`** (`application/tools/normalize.py`), optional in `ToolRegistry`:
   repairs exactly two meaning-preserving mistakes before validation, a JSON-encoded string
   where the schema allows an array, and a `host` of the form `name (ip)`. Every repair is
   listed in `ToolResult.coercions`, written to the TOOL_CALL ledger entry (`data.coercions`)
   and shown to the model. Nothing else is guessed: unknown names, invented sources and
   wrong field names still fail validation. `investigation.lenient_arguments` (default
   true) switches it; strict mode is a Phase 3 ablation flag.
3. **`ForcedCause`** (domain): every forced ESCALATE carries one of `gate`, `challenger`,
   `tie`, `no_valid_vote`, `parse`, `budget`, `infrastructure`, `internal`
   (`TriageOutcome.forced_cause`, DECISION entry `data.forced_cause`). The invariant is
   `forced` if and only if a cause is set. Model-server errors and timeouts are
   `infrastructure`; Phase 3 re-runs those pairs instead of scoring them.

## Consequences

- Phase 2 dev numbers (prompt v1, strict arguments) are not comparable with Phase 3 runs;
  the ledger's template versions and `coercions` make the difference explicit.
- Lenient repair helps small models and measures slightly less raw tool-use ability. The
  share of repaired calls is reported per model, and strict mode is available as an ablation.
- The checklist (`config/checklists.yaml` v1) and the gate are unchanged.

## Addendum (2026-12-05): read timeouts

The v2 re-check showed the real cause of the Phase 2 timeouts: the decision call re-evaluates
the whole prompt (about 5,500 tokens), which can take longer than 600 s on the reference CPU
under memory pressure. The HTTP layer retried read timeouts, so each retry queued a duplicate
request behind the abandoned one on Ollama's single request slot, and the failures cascaded.
Now read timeouts are **not retried** (connection errors and HTTP 5xx still are), the
default request timeout is 1,800 s (`llm.request_timeout_seconds`), and the experiment runner
re-runs the pair as an infrastructure failure (ADR 0018).
