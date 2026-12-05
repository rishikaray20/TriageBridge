# E3 ablations and the Phase 3 experiment specs (work package X)

Written 2026-12-05. Code: `src/triagebench/application/strategies/{views,ablation,review}.py`
plus small default-preserving additions to `gate.py`, `tool_loop.py`, `evidence.py`,
`base.py` and `llm_factory.py`. Configuration: the E3 block at the end of
`config/strategies.yaml`; specs in `experiments/`. Tests:
`tests/unit/application/strategies/test_ablations.py` and `test_experiment_specs.py`.

## Ablation parameters

All run through the unchanged `TriageStrategy` interface and `StrategyRegistry.variant`.

| Param | Kinds | Values (default first) | Effect |
|---|---|---|---|
| `status_view` | every tool-using kind (`react`, `self_consistency`, `self_refine`, `cove`, `evidence_sufficient`) | `full`, `coverage_blind` | `coverage_blind`: both empty statuses are shown to the model as `empty` with the neutral text `No results.` (tool loop and challenger summary); the system prompt is `react/system_coverage_blind@v1` (no explanation of coverage statuses, no "confirm coverage with check_coverage" advice). The gate, the TOOL_CALL ledger entries and the outcome keep the real statuses. |
| `gate_requirements` | `evidence_sufficient` | all four, or a non-empty subset of `coverage_verified`, `positive_benign_evidence`, `empty_results_covered`, `checklist_satisfied` | The gate evaluates only these; the others produce no unmet entry and no feedback message. |
| `review` | `evidence_sufficient` | derived from `challenger` (`none` / `challenger`), or `none`, `challenger`, `same_context` | `same_context`: `SameContextReviewer` asks the investigating conversation (`review/same_context@v1`, no tools) to review its own dismissal with the challenger's reply schema. |
| `tools`, `max_steps`, `extra_round_steps` | existing | | unchanged meaning |

### Build-time validation (ConfigurationError)

- A requirement the configured tools cannot meet: `coverage_verified` without
  `check_coverage`; `positive_benign_evidence` without any `positive_evidence_tools`;
  `checklist_satisfied` without every tool named in `config/checklists.yaml` checks.
  Removing `check_coverage` therefore requires an explicit `gate_requirements` list.
- `status_view: coverage_blind` with `coverage_verified` or `empty_results_covered`
  enforced: their gate feedback explains coverage (`empty_with_coverage`, "call
  check_coverage"), which would undo the blind view.
- `challenger: true` with `review` other than `challenger`.
- `extra_round_steps > max_steps` (the gate round must not out-budget the investigation).
  Existing configs (8 / 4) are unaffected; budget variants set both (4 / 2, 12 / 6).
- `gate_requirements: []`, unknown requirement or review names (pydantic).

### Ledger (self-describing results)

- Every DECISION entry of a tool-using kind carries `data.ablation`:
  `{status_view, tools (sorted), max_steps}` and, for `evidence_sufficient`,
  `{gate_requirements, review, extra_round_steps}`. `direct_prompt` has none.
- GATE entries add `enforced` (the requirements the gate checked).
- Same-context reviews are CHALLENGE entries with `reviewer: same_context` and
  `template: review/same_context@v1`; the fresh-context challenger's entries are unchanged.
- Templates used are in DECISION `data.templates` as before (the blind system prompt and the
  review prompt appear there).

### Decisions

- **No new `ForcedCause`.** A same-context reviewer's disagreement uses
  `ForcedCause.CHALLENGER` (meaning "a reviewer of a gated dismissal disagreed"); the
  reviewer type is in the CHALLENGE entry and in `ablation.review`. Analysis that needs to
  separate them groups by configuration, which already differs. The DECISION key
  `challenger_verdict` is reused for both reviewers.
- **Blind text drops the query header.** Empty-result texts are built in several tools
  (`tools/render.py:empty_text`, `tools/alerts.py` `NO_ALERTS_NOTE`, `tools/coverage.py`,
  `tools/enrich.py`) and all explain coverage or evidential value, so the blind view replaces
  the whole text rather than trying to cut it.
- **Known limitation of `coverage_blind`.** Tool descriptions in the tool schemas (Python,
  `application/tools/*.py`, not prompts) still say that empty results state coverage, and
  `check_coverage` (if offered) still reports coverage in its own HIT text. The ablation
  removes the status distinction and the prompt's rule, not the coverage tool; combine with
  `tools` to remove that too.
- **Step budget.** `max_steps` bounds the main investigation; `evidence_sufficient` may add
  one gate round of `extra_round_steps`. Its ceiling is `max_steps + extra_round_steps` tool
  calls (8 + 4 by default), react's is `max_steps`. E3 scales the extra round with the main
  budget (half), so the comparison at each budget keeps the default ratio; report the actual
  steps per alert (`TriageOutcome.steps`) next to the budget.

## Which E3 question each config answers (`experiments/e3_ablations.yaml`, llama3.2:3b)

| Config (label) | Compared with | Question |
|---|---|---|
| `react`, `evidence_sufficient` | | Baselines repeated inside E3 |
| `react_coverage_blind` | `react` | Does telling the model about coverage statuses (prompt + status view) change its dismissals? |
| `evidence_sufficient_gate_no_negative_rule` | `evidence_sufficient` | How much of the gate's effect comes from its coverage requirements (model still sees statuses)? |
| `evidence_sufficient_no_negative_rule` | `evidence_sufficient`, the gate-only variant | Negative-evidence rule fully off (gate and view): FNR without it |
| `react_no_coverage_tool` | `react` | Does offering `check_coverage` matter without a gate? |
| `evidence_sufficient_no_coverage_tool` | `evidence_sufficient` | Gate without coverage verification (the gate cannot demand it) |
| `evidence_sufficient_challenger` | `evidence_sufficient_same_context` | Separate- vs same-context review of gated dismissals (override rate on attacks vs benign) |
| `react-steps4`, `react`, `react-steps12` | each other | Step-budget sensitivity of react |
| `evidence_sufficient-steps4`, `evidence_sufficient`, `evidence_sufficient-steps12` | each other | Step-budget sensitivity of the gate (extra round 2 / 4 / 6) |
| `e3_ablations_strict_args.yaml`: `react-strict-args`, `evidence_sufficient-strict-args` | `react`, `evidence_sufficient` in `e3_ablations` | Lenient argument repair (ADR 0017) on vs off |

## Experiment specs

All `alert_set: dev_sample`, `seeds: [0]`, `temperatures: [null]`, `max_attempts: 2`.
`limit` is provisional (the lead sets final sizes).

| File | Configs | Models | limit | lenient |
|---|---|---|---|---|
| `e1_published_baselines.yaml` | direct_prompt, react, self_consistency, self_refine, cove | llama3.2:3b, qwen3:1.7b | 20 | on |
| `e2_evidence_sufficient.yaml` | evidence_sufficient, evidence_sufficient_challenger | llama3.2:3b, qwen3:1.7b | 20 | on |
| `e3_ablations.yaml` | 13 (table above) | llama3.2:3b | 20 | on |
| `e3_ablations_strict_args.yaml` | react, evidence_sufficient | llama3.2:3b | 20 | off |
| `e4_classical.yaml` | escalate_all, severity_threshold, gbdt_classifier | `none` (per config) | none (whole dev sample) | on (unused) |
| `e5_cost_latency.yaml` | react, evidence_sufficient | llama3.2:1b, qwen3:1.7b, llama3.2:3b, qwen3:4b, ministral-3:3b, granite4:3b | 10 | on |

- E4 `models: [none]`: the classical factories ignore the model argument
  (`classical/factories.py`); the strategies report their own model id: `escalate_all` ->
  `none`, `severity_threshold` -> `severity-k<k>`, `gbdt_classifier` -> the model hash
  (`classical/strategies.py`, `_Identity(...)`). So `RunConfig.model` (`none`) and the
  outcome's `model` differ for the last two.
- E5 models: every entry of `config/models.yaml` with `fits_this_machine: true` in bands
  1-2b and 3-4b. Four are `pulled: false` (llama3.2:1b 1.32 GB, qwen3:1.7b 1.36 GB,
  ministral-3:3b 2.95 GB, granite4:3b 2.10 GB: about 7.7 GB to download, below the 10 GB
  ask-first limit but worth confirming with the owner given disk and time). qwen3:1.7b is
  also needed for E1/E2.

## Verified (sources)

- Prompt versioning: `src/triagebench/adapters/prompts/jinja.py` `_resolve` returns the
  highest version of a name when no `@vN` is pinned, so a `react/system.v3.j2` would have
  silently replaced v2 for every strategy. The blind prompt is therefore a new name,
  `react/system_coverage_blind.v1.j2`. Golden files were regenerated with
  `TB_UPDATE_GOLDEN=1`; an MD5 comparison before/after shows every existing golden file
  unchanged; two new ones were added (`react__system_coverage_blind_at_v1.txt`,
  `review__same_context_at_v1.txt`). Both new templates pass the denylist tests.
- Empty-result texts: `application/tools/render.py` `empty_text` ("No ..., BUT coverage is
  incomplete ... NOT evidence" / "... complete coverage ..., so this absence is
  meaningful"), `tools/common.py` and `tools/search.py` (header + `empty_text`),
  `tools/alerts.py` (`NO_ALERTS_NOTE`), `tools/coverage.py` and `tools/enrich.py` (status
  `EMPTY_NO_COVERAGE`). `QueryStatus.is_empty` (`domain/query.py`) covers both statuses.
- `check_coverage` is not a checklist check (`config/checklists.yaml`: only count_events,
  enrich_entity, logon_timeline, related_alerts, search_events), so removing it only
  affects `coverage_verified`.
- Ledger data freezing: `domain/frozen.py` `freeze_mapping` turns lists into tuples
  (tests compare tuples); `session.sanitize_entry` thaws them back to JSON arrays.
- Spec format: `docs/PLAN_PHASE3.md` "Spec format". The spec test reads the files with plain
  `yaml.safe_load` (PyYAML, already a dependency), not the runner's parser.
