# 0015. Challenger in a fresh context

Date: 2026-12-03. Status: accepted.

## Context

Self-Refine and Chain-of-Verification review a decision in the same context as the
investigation, so the reviewer sees, and tends to agree with, its own reasoning. We want an
ablation that tests whether a reviewer *without* that reasoning catches more wrong
dismissals.

## Decision

`evidence_sufficient_challenger` is `evidence_sufficient` with `challenger: true`. After a
DISMISS has passed the gate, `Challenger` (`application/strategies/evidence.py`) calls the
same model in a **fresh context** (new system prompt `challenger/system`, no tools) that
contains only:

- the alert (the same safe rendering the agent saw), and
- a structured evidence summary of every investigation step: step number, tool, arguments
  (JSON), status, row count and the tool's result text, compacted and truncated to
  `summary_chars` (default 300),
- the proposed decision ("dismiss").

It never sees the first agent's messages, reasoning, rationale or cited-step choices. It is
asked to argue the attack hypothesis and to reply `{"verdict": "dismiss"|"escalate",
"argument": ...}`. If it says escalate, the outcome is a forced ESCALATE with its argument
as the reason. An invalid reply (after one repair) also escalates. Each review is a
CHALLENGE ledger entry (verdict, argument, overrode, steps shown, template version).

## Consequences

- Costs one extra model call per gated dismissal only.
- Tool arguments come from the first agent and could, in principle, carry its words (for
  example a free-text search). We accept this; the arguments are queries, not reasoning.
- The challenger is the same small model; it may be biased towards escalation. Phase 3
  compares its override rate on benign and attack alerts.
