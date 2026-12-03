# Phase 2 plan: LLM layer, tools, ledger, strategies, baselines

Status: in progress (started 2026-12-03). Phase 3 (large runs, statistics, dashboard, paper)
is out of scope. **The test split is never touched in Phase 2**: runs use the dev sample
(russellmitchell) only, and training or tuning uses dev scenarios only.

## Step 0 findings

- Phase 1 gates: integration 14/14 green (including the leakage scan over all live indices);
  static gates green at the last Phase 1 commit (`b2315c6`). Lab healthy; 8 alert indices and
  `telemetry-russellmitchell` (1,429,798 events) present.
- Ollama 0.40.19 runs natively. Pulled `qwen3:4b` (2.50 GB) and `llama3.2:3b` (2.02 GB);
  4.5 GB in total, under the 10 GB ask-first threshold. Larger bands are registered in
  `config/models.yaml` but not pulled (this machine has 7.7 GB RAM, ADR 0011).
- Smart App Control blocks scipy's `_vode` DLL, so scikit-learn cannot be imported natively.
  LightGBM 4.7 loads and trains natively and saves models as text (no pickle), so the GBDT
  baseline uses LightGBM's native `Booster` API (ADR 0016).
- `gh` is not installed and no git remote exists; publishing waits for the owner.

## Architecture additions

```
domain/   llm.py (messages, tool calls, params, responses)  investigation.py (TimeHorizon,
          InvestigationContext, ToolResult)  ledger.py (hash-chained entries)
          triage.py (GateRequirement, GateResult, TriageOutcome accounting)
          query.py (+ message text search, CountResult)
ports/    llm.py ChatModel   tools.py InvestigationTool, AssetDirectory   ledger.py
          LedgerWriter/Factory/Reader   prompts.py PromptRenderer   strategy.py
          TriageStrategy, RunContext   classifier.py AlertClassifier   alerts.py
          + AlertSearch   telemetry.py + TelemetryQuery.count_by
application/tools/        one class per tool + ToolRegistry (written first, shared)
application/strategies/   collaborators, base (Template Method), 7 LLM strategies, gate,
                          classical baselines, StrategyRegistry (shared)
application/runs.py       TriageRunService (one alert, dev sample; refuses the test split)
adapters/llm/             OllamaChatModel, OpenAICompatibleChatModel, CachedChatModel
adapters/ledger/          JSONL ledger (writer, factory, reader/verifier)
adapters/prompts/         Jinja2 renderer over prompts/
adapters/config/          YAML loaders for models, strategies, checklists, assets
adapters/classifier/      LightGBM model store
adapters/opensearch/      + text search, count_by, AlertSearch
evaluation/baselines.py   label-dependent training/tuning (GBDT, severity k) on dev scenarios
```

Conventions added in Phase 2 (also in CLAUDE.md):

- **pydantic at the LLM edge.** Model output and tool arguments are untrusted input, so
  their schemas are pydantic models in `ports/tools.py`, `application/tools` and
  `application/strategies`. The domain stays standard-library only (ADR 0013).
- **Prompts are files.** Every prompt is a versioned Jinja2 template under `prompts/`; the
  `name@version` goes into every ledger entry. No prompt text in Python code.
- **No ground truth in agents.** A new import-linter contract forbids
  `triagebench.application.tools`, `triagebench.application.strategies`,
  `triagebench.application.runs`, `triagebench.adapters.llm`, `triagebench.adapters.prompts`
  and `triagebench.adapters.ledger` from importing `triagebench.ports.ground_truth`,
  `triagebench.domain.ground_truth` and `triagebench.adapters.ground_truth`.
- **Failures are data.** Model errors, invalid JSON, unknown tools and invalid arguments are
  recorded in the ledger and end in a forced ESCALATE; they never crash a run.

## Key decisions (ADRs)

| ADR | Decision |
|---|---|
| 0012 | Tool time horizon: 24 h back, 1 h ahead of the alert time by default; requests are clamped, never rejected. |
| 0013 | LLM layer: Ollama first, OpenAI-compatible off by default, keys from env only; SQLite response cache keyed by digest + params + messages + tools + schema; pydantic at the LLM edge. |
| 0014 | Evidence-sufficiency gate: deterministic checks over the investigation steps, citation-based, checklist in `config/checklists.yaml`; one extra round, then ESCALATE. |
| 0015 | Challenger: fresh context with the alert and a structured evidence summary only. |
| 0016 | Classical baselines: LightGBM, trained on fox/harrison/santos, validated on russellmitchell; severity k tuned on the same training scenarios. |

### Decision protocol shared by all LLM strategies

The model investigates with native tool calling. Every tool result is shown as
`[step N] <tool> -> <status> ...`. The final decision is a JSON object validated by pydantic:

```json
{"decision": "dismiss|escalate", "rationale": "...",
 "evidence_steps": [1, 3], "benign_evidence_steps": [3]}
```

The gate checks the *cited* steps: `benign_evidence_steps` must include a HIT from a
positive-evidence tool; every cited empty result must be EMPTY_WITH_COVERAGE. Coverage and
checklist requirements are checked against all steps of the investigation.

## Work packages (parallel, by file ownership)

| Package | Owner | Files |
|---|---|---|
| Foundation: domain, ports, settings, registries, plan | lead | listed above as shared |
| A. LLM adapters, cache, models registry, Ollama notes | agent | `adapters/llm/`, `config/models.yaml`, `docs/notes/ollama_api.md`, ADR 0013 |
| B. Tools, OpenSearch extensions, assets | agent | `application/tools/*` (not the registry), `adapters/opensearch/`, `adapters/assets/`, `config/assets.yaml`, ADR 0012 |
| C. Ledger and run service | agent | `adapters/ledger/`, `application/runs.py`, ledger tests |
| D. LLM strategies, gate, prompts | agent | `application/strategies/` (not classical/, not registry), `adapters/prompts/`, `adapters/config/`, `prompts/`, `config/strategies.yaml`, `config/checklists.yaml`, `docs/agent_design.md`, ADR 0014, 0015 |
| E. Classical baselines | agent | `application/strategies/classical/`, `adapters/classifier/`, `evaluation/`, ADR 0016 |
| Integration: container, CLI, import contracts, CLAUDE.md, README, runs | lead | `bootstrap/`, `interfaces/`, `pyproject.toml`, `scripts/` |

## Definition of done (Phase 2)

- All seven LLM strategies (direct_prompt, react, self_consistency, self_refine, cove,
  evidence_sufficient, evidence_sufficient + challenger) and three classical baselines
  (escalate_all, severity_threshold, gbdt_classifier) run through `TriageStrategy`.
- `tb triage sample --split dev --n 20` completes for every strategy with one small model;
  `tb ledger verify` passes for every run.
- All quality gates green; import-linter proves no tool or strategy can import ground truth.

## Run budget on this machine

CPU-only inference (i3-1305U, 7.7 GB). Phase 2 runs use `llama3.2:3b` or `qwen3:4b` with
`num_ctx` 8192, at most 8 tool steps, and self-consistency with N = 3 (Phase 3 may raise
N). Responses are cached, so reruns are cheap.
