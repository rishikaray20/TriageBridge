# 0001. Hexagonal architecture with enforced layers

Date: 2026-12-02. Status: accepted.

## Context

TriageBench-Local will grow from a data pipeline (Phase 1) into an agent benchmark (Phase 2)
and an experiment harness (Phase 3). New datasets, log types, SIEM backends, LLMs and triage
strategies must be addable without editing existing classes, and the research claims depend
on the agent never seeing ground truth.

## Decision

Use ports and adapters with six layers: `domain`, `ports`, `application`, `adapters`,
`bootstrap`, `interfaces`. Dependencies point inwards only. import-linter contracts enforce
the rules in CI:

- `domain` imports nothing internal and no third-party package.
- `application` imports only `domain` and `ports`.
- `adapters` never import `application`, `bootstrap` or `interfaces`.
- `interfaces` never imports `adapters`; only `bootstrap` wires concrete classes.
- Only `bootstrap` and `evaluation` may import `adapters.ground_truth`, and agent-facing
  layers may not reach it even indirectly (ADR 0006, ADR 0009).

Extension points are registries (`ParserRegistry` now; strategy and provider registries
later) populated in `bootstrap`. Every port has a reusable contract-test suite.

## Consequences

More files and indirection than a script. In exchange, layer violations fail CI, adapters
are swappable and tested against the same contract, and label isolation is a checked
property rather than a convention.
