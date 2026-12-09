# 0022. Deterministic `enrich_entity`, explicit argument repair, gate message syntax

Date: 2026-12-09. Status: accepted (final build, Step 2, issues 3 and 4).

## Context

- **Issue 3.** `enrich_entity` returned `empty_no_coverage` for any IP that is not a
  documented asset (E0b: 192.168.230.122), though `ipaddress` classifies every address
  offline and deterministically. The status told the model "data is missing" when a fact
  was known, and made a cited enrichment count as "not evidence" in the gate.
- **Issue 4.** Across all prompt-v2 ledgers (236 tool calls), 34 failed argument
  validation. 22 of them used `source` where the schema has the list `sources`
  (`search_events` 14, `count_events` 8). The gate's own checklist message wrote
  `search_events (source=apache.access)`, and the model copied it. The rest were
  ambiguous names (`entity` for `entity_timeline`, `text` for `logon_timeline`,
  `sources` for `related_alerts`) and a missing `field` for `count_events`.

## Decision

1. `enrich_entity`: a documented asset is a HIT; any valid IP is a HIT (its class is known);
   only an undocumented host *name* stays `empty_no_coverage`. A HIT computed from the
   argument alone is marked **`ToolResult.derived`** (new domain field, recorded in the
   TOOL_CALL ledger entry). The gate's positive-benign-evidence requirement ignores
   derived results: "the address is private" is a fact, not an explanation. Without this,
   the fix would have let the pilot's react failure ("private IPs, likely a test
   environment") pass the gate. The gate truth table gains a `derived_hit` state.
2. `ArgumentNormalizer` becomes a sequence of `ArgumentRepair` rules (open for new rules,
   closed for modification): `SingularAlias` (`source` -> `sources`, wrapped in a list,
   only when the schema has `sources` and no `source`, never overwriting a given list),
   `ListFromString`, `HostWithoutIp`. Every repair is a `coercions` note in the ledger and
   counts towards `argument_repairs`. Ambiguous names are never guessed.
3. Gate checklist messages use the tools' real syntax:
   `search_events with sources=["apache.access"]`.
4. Tool descriptions state the argument names that small models got wrong
   (`entity_timeline`: host or user, no `entity`; `logon_timeline`: no text filter;
   `count_events`: `field` is required; `related_alerts`: no sources). The `toolset`
   fingerprint (ADR 0021) records the change.

## Consequences

- Tool schemas and descriptions changed, so cached responses from earlier runs no longer
  match; dev timings are re-measured (Step 6).
- The share of repaired calls stays reported per model; strict mode remains an ablation.
