# Agent design: LLM triage strategies, the evidence gate and prompts

Package D of Phase 2. Code: `src/triagebench/application/strategies/` (except
`registry.py` and `classical/`), `adapters/prompts/`, `adapters/config/`, `prompts/`,
`config/strategies.yaml`, `config/checklists.yaml`. Decisions: ADR 0014 (gate) and
ADR 0015 (challenger). Sources: `docs/notes/strategy_sources.md`, `docs/notes/rule_groups.md`.

## Structure

`LlmTriageStrategy` (`base.py`) is a **Template Method**: `triage(alert, context)` renders
the main system template, opens a `TriageSession`, calls the strategy hook `_decide`, turns
any `ForcedEscalation` into a forced ESCALATE and writes the DECISION entry. Every concrete
strategy subclasses it once; behaviour comes from **composed collaborators**:

| Collaborator | Module | Role |
|---|---|---|
| `PromptRenderer` (port) / `JinjaPromptRenderer` | `adapters/prompts/jinja.py` | versioned templates |
| `ToolLoopRunner` | `tool_loop.py` | think-act-observe loop, step budget, loop detection |
| `DecisionRequester` + `DecisionParser` | `decide.py`, `protocol.py` | structured decision, one repair |
| `Budget` / `BudgetGuard` | `budget.py` | steps, tokens, wall time |
| `TriageSession` | `session.py` | model calls, tool steps, accounting, ledger (`RunContext.ledger`) |
| `EvidenceSufficiencyGate` + `Checklist` | `gate.py`, `checklist.py` | deterministic DISMISS gate |
| `Challenger` | `evidence.py` | fresh-context review |

`register_llm_strategies(registry, deps)` (`llm_factory.py`) registers one factory per kind:
`direct_prompt`, `react`, `self_consistency`, `self_refine`, `cove`, `evidence_sufficient`
(the challenger is `evidence_sufficient` with `challenger: true`). Parameters come from
`config/strategies.yaml` and are validated by pydantic per kind (unknown keys are errors).

## Decision protocol

- Tools are offered with native tool calling. Each executed call is a numbered step; its
  result is shown as `[step N] <tool> -> <status> rows=R` plus the tool's text
  (`common/tool_result`).
- After the loop, the decision is requested **without tools** and with `response_schema`
  (`common/decision`):
  `{"decision": "dismiss|escalate", "rationale": str, "evidence_steps": [int],
  "benign_evidence_steps": [int]}`, validated by `DecisionModel` (extra keys ignored;
  code fences and `<think>` blocks are stripped; lone surrogates replaced).
- An invalid reply gets ONE repair message with the validation error (`common/repair`);
  a second invalid reply writes a final PARSE_FAILURE and forces ESCALATE.

## State diagram (tool loop, gate, challenger)

```mermaid
stateDiagram-v2
    [*] --> Investigate
    state Investigate {
        [*] --> CheckBudget
        CheckBudget --> Forced: tokens or wall time exhausted
        CheckBudget --> ModelTurn: within budget
        ModelTurn --> Forced: model error
        ModelTurn --> RunTools: tool calls
        ModelTurn --> [*]: no tool calls (answered)
        RunTools --> [*]: identical consecutive call (loop detected)
        RunTools --> [*]: step budget reached
        RunTools --> CheckBudget: more steps allowed
    }
    Investigate --> RequestDecision: no tools, response_schema
    RequestDecision --> Repair: invalid JSON
    Repair --> Forced: invalid again (PARSE_FAILURE)
    Repair --> Decided: valid
    RequestDecision --> Decided: valid
    Decided --> Final: ESCALATE (never gated)
    Decided --> Gate: DISMISS (evidence_sufficient only)
    Gate --> ExtraRound: unmet, round 0 (feedback lists what to do)
    ExtraRound --> Investigate: at most extra_round_steps calls
    Gate --> Forced: unmet, round 1
    Gate --> Challenger: passed, challenger enabled
    Gate --> Final: passed
    Challenger --> Final: agrees (dismiss)
    Challenger --> Forced: disagrees or invalid reply
    Forced --> Final: ESCALATE, forced, reason recorded
    Final --> [*]: DECISION entry
```

## Strategies and our reading of the baselines

| Strategy | Reading and adaptation |
|---|---|
| `direct_prompt` | The alert only, no tools, one structured decision (`direct/system`). Lower bound for tool use. |
| `react` | ReAct (Yao et al. 2022, arXiv:2210.03629) interleaves reasoning and actions whose observations feed back. We use native tool calling: the model's text turns are its thoughts, tool calls its actions, numbered results its observations, under a step budget (default 8). |
| `self_consistency` | Self-consistency (Wang et al. 2022, arXiv:2203.11171) samples diverse reasoning paths and takes the majority answer. We run N independent ReAct investigations (default N = 3, Phase 2 budget) at temperature 0.7 with fixed seeds (one per sample) and vote on the final decisions. Unparseable samples abstain (the paper aggregates parsed answers). A tie, or no valid vote, is a forced ESCALATE. `score` = share of ESCALATE votes. |
| `self_refine` | Self-Refine (Madaan et al. 2023, arXiv:2303.17651): the same model generates, critiques its output and refines it. After ReAct and the draft decision, in the SAME conversation, the model writes feedback (`self_refine/feedback`, no tools, free text) and then a revised structured decision (`self_refine/refine`). `refine_rounds` (default 1) iterations; the paper's stopping rule is replaced by a fixed count. |
| `cove` | Chain-of-Verification (Dhuliawala et al. 2023, arXiv:2309.11495): draft, plan verification questions, answer them, final verified response. We use the joint/2-step reading in the same context: ReAct draft decision, then planning (`cove/plan`, at most `verification_questions`), then answers citing steps (`cove/answer`), then the final decision (`cove/final`). No tools in verification; answers condition on the draft (the paper's factored variant, which avoids this, is not implemented). |
| `evidence_sufficient` | Ours: ReAct plus the deterministic evidence-sufficiency gate (ADR 0014), one extra round, then forced ESCALATE. Same system prompt as `react`. |
| `evidence_sufficient_challenger` | Ours: `evidence_sufficient` plus a fresh-context challenger of every gated DISMISS (ADR 0015). The separate-context counterpart of the same-context reviews in `self_refine` and `cove`. |

### Phase 3 ablation variants (E3, `docs/notes/ablations.md`)

| Strategy | Change against its base |
|---|---|
| `react_coverage_blind` | `react` with `status_view: coverage_blind`: both empty statuses are shown as `empty`, and the system prompt (`react/system_coverage_blind`) omits the coverage rule. |
| `evidence_sufficient_gate_no_negative_rule` | Gate without `coverage_verified` and `empty_results_covered`; the model still sees real statuses. |
| `evidence_sufficient_no_negative_rule` | The gate change above plus the coverage-blind view: the negative-evidence rule fully off. |
| `react_no_coverage_tool`, `evidence_sufficient_no_coverage_tool` | Without `check_coverage`; the gate does not demand `coverage_verified`. |
| `evidence_sufficient_same_context` | The gated DISMISS is reviewed in the same conversation (`review/same_context`) instead of by the fresh-context challenger. |

Step budgets (4/8/12) and strict tool arguments are experiment-level overrides and flags
(`experiments/e3_ablations*.yaml`). The DECISION entry's `data.ablation` records the active
settings; GATE entries record the `enforced` requirements.

## Budgets and failure handling

| Situation | Handling |
|---|---|
| Step budget (`max_steps`, default 8) reached | Remaining calls of the turn are skipped (TOOL_CALL `skipped`); the decision is requested without tools, with "the tool budget is used up". |
| Identical consecutive tool call (`max_identical_calls`, default 2) | Not run (TOOL_CALL `skipped`, summary `loop_detected`); the decision is requested. |
| Unknown tool, invalid arguments | `ToolRegistry.execute` returns an ERROR result; it is shown to the model, counted as a step and recorded. |
| Token budget (`max_tokens`, prompt + completion over the alert) or wall time (`max_seconds`) | Checked before every model call; exhausted -> forced ESCALATE. Cached responses count their original tokens, so reruns reproduce the same decision. |
| `ExternalServiceError` from the model | MODEL_TURN with status `error`; forced ESCALATE with cause `infrastructure` (re-run by the experiment runner, ADR 0017). Read timeouts are not retried. |
| Invalid decision twice | PARSE_FAILURE entries (`repairable`, `final`); forced ESCALATE (a self-consistency sample abstains instead). |
| Other `TriageBenchError` | Forced ESCALATE "internal error: ..." (strategies never raise for model/tool failures). |

## Ledger entries

Every entry carries `prompt_template_version` = `name@version` of the main system template
(`react/system@v1` or `direct/system@v1`) and `data.phase` (`investigate`, `decide`,
`feedback_1`, `refine_1`, `verify_plan`, `verify_answer`, `final`, `gate_round`,
`challenge`), plus `data.sample` for self-consistency. Model-derived strings are made valid
UTF-8 before writing (`sanitize_entry`).

| Kind | Written | Content |
|---|---|---|
| MODEL_TURN | every model call | tokens, latency; `data`: cached, seed, model digest, tool-call names, content preview (<= 300 chars); status `ok` or `error` |
| TOOL_CALL | every tool call (also skipped ones) | tool, arguments, status, summary; `data`: coverage_verified, host, window, sources, row_count, truncated, detail, query_echo, coercions (argument repairs, ADR 0017) |
| PARSE_FAILURE | each invalid decision/challenge reply | error, content preview, `repairable` or `final` |
| GATE | each gate evaluation (`evidence_sufficient*`, DISMISS only) | round, passed, unmet, messages, checklist_version, matched groups, required sources and checks, cited steps |
| CHALLENGE | each challenger review | verdict, argument, overrode, valid, steps shown, template |
| DECISION | once per alert | decision, rationale, total tokens and seconds; `data`: cited steps, forced, forced_reason, forced_cause, score, steps, parse_failures, gate_unmet, templates used, votes (self-consistency), challenger_verdict |

Per strategy: `direct_prompt` MODEL_TURN (+ repair) and DECISION; `react` adds TOOL_CALLs;
`self_consistency` repeats the investigation per sample; `self_refine`/`cove` add review
MODEL_TURNs; `evidence_sufficient` adds GATE entries; the challenger variant adds CHALLENGE.

## Prompts

Every prompt is a file `prompts/<group>/<name>.v<N>.j2`, rendered by `JinjaPromptRenderer`
(StrictUndefined, no autoescaping, trimmed blocks, output stripped). `render("react/system")`
picks the highest version; `react/system@v1` pins one. The DECISION entry lists every
template version used. Golden files in `tests/golden/prompts/` (regenerate with
`TB_UPDATE_GOLDEN=1`).

What the model sees of an alert (`alert_view.py`): rule id, description, level, groups,
host name and IP, time (UTC), detector, and an allowlist of raw fields (`SAFE_RAW_FIELDS`:
location, decoder, full log line, source/destination addresses and ports, users, URL,
Suricata signature, DNS query, TLS SNI, auditd fields, MITRE technique, firedtimes). Never
shown: alert id and provenance (AMiner ids and file names contain the scenario name), the
scenario id, `data.alert.metadata.*` and every other raw field. A test renders every
template with synthetic alerts and scans output and template sources for scenario names,
dataset names and the attack-phase names (ADR 0009). The raw log line is detector-visible
data; on real alerts it may contain attacker-chosen strings (for example a tool's user
agent), which is legitimate evidence.
