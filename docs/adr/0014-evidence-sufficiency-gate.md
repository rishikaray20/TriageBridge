# 0014. Evidence-sufficiency gate before a DISMISS

Date: 2026-12-03. Status: accepted (the owner reviews the checklist and gate before Phase 3).

## Context

The research question is whether a small local agent can triage alerts without silently
dismissing attacks. A language model can "dismiss" because it found nothing, even when the
logs it searched were missing, or because a plausible story sounds benign. We want a check
that is independent of the model, reproducible and auditable.

## Decision

`evidence_sufficient` is ReAct plus `EvidenceSufficiencyGate`
(`application/strategies/gate.py`), plain deterministic code, no LLM:

- **Citation-based.** The decision JSON cites `evidence_steps` and `benign_evidence_steps`
  (step numbers of the tool results). The gate checks the cited steps, so the agent must
  point at its evidence.
- **Four requirements** (`GateRequirement`):
  1. *coverage_verified*: some `check_coverage` step (status not error/unsupported) has
     `coverage_verified ⊇` the required sources of the alert's rule groups,
     `host == alert.host.name` and a window containing the alert time;
  2. *positive_benign_evidence*: some cited benign step exists, is a HIT, and its tool is in
     `positive_evidence_tools` (absence of bad signs is not an explanation);
  3. *empty_results_covered*: no cited step is EMPTY_NO_COVERAGE, ERROR or UNSUPPORTED
     (empty results count only as EMPTY_WITH_COVERAGE). Citations of non-existent steps are
     ignored here and reported under (2) when they are benign citations;
  4. *checklist_satisfied*: every check required by the matched rule groups (or `default`)
     ran with a status other than error/unsupported (and over the named source, if any).
- **Checklist in configuration.** `config/checklists.yaml` (versioned, `version: 1`) maps
  the Wazuh rule groups observed in the dev scenarios (docs/notes/rule_groups.md) to checks
  and sources; requirements are the union over the alert's groups.
- **One extra round.** If a DISMISS fails, the gate's messages (concrete instructions such
  as "call check_coverage for host X with a window containing T for sources A, B") are
  shown to the agent, which gets one more tool round (`extra_round_steps`, default 4) and
  decides again. If that DISMISS also fails, the outcome is a forced ESCALATE.
- **ESCALATE is never gated**; escalating is always allowed.
- **Everything is recorded.** Each evaluation is a GATE ledger entry with round, unmet
  requirements, messages, checklist version, matched groups, required sources and checks,
  and the cited steps. The outcome carries the last `GateResult`.
- The agent's system prompt is the same as plain ReAct (`react/system`), so the gate and
  its feedback are the only difference between `react` and `evidence_sufficient`.

## Consequences and limitations

- The gate checks **form, not meaning**. An agent can cite a HIT that does not support a
  benign hypothesis (for example a logon timeline that shows the attacker). Phase 3 should
  measure how often gated dismissals cite irrelevant evidence (manual review of a sample).
- Correctness depends on the tools filling `ToolResult.sources`, `host`, `window` and
  `coverage_verified` faithfully (package B).
- The checklist encodes analyst judgement and adds steps; small models may run out of
  their step budget and escalate more. This is the intended trade-off (fewer silent
  dismissals at the cost of analyst workload) and is what Phase 3 measures.
- Checklist changes change results; the version is in every GATE entry.
