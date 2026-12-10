# Quality report (v0.9.0, 2026-12-10)

Audit of the repository at the v0.9.0 release commit, against the engineering rules in
`CLAUDE.md` and the final-build brief. Every figure below was measured on this date with
the command shown. A row marked "exception" names the rule it breaks and why.

## Gates

| Gate | Command | Result |
|---|---|---|
| ruff (strict) and ruff format | `docker compose --profile dev run --rm dev scripts/gates.sh` | pass |
| mypy `--strict`, src and tests | same | pass (309 files) |
| import-linter | same | 8 of 8 contracts kept |
| unit tests and coverage | same | 1,727 passed natively, 36 deselected (integration, slow, llm). Coverage 98.75 % (required 85 %) |
| secrets, dependency audit | `bash scripts/gates.sh security` (natively) | detect-secrets clean against `.secrets.baseline`; pip-audit "No known vulnerabilities" (97 packages, hashes required); npm audit 0 vulnerabilities |
| web | `cd web && npm run typecheck && npm run lint && npm run format:check && npm run coverage` | pass. 14 tests; lines 100 %, statements 100 %, functions 100 %, branches 82.85 % (required 80 %) |
| integration (live OpenSearch, random index prefix) | `docker compose --profile dev run --rm dev scripts/gates.sh integration` | 31 passed, including the read-only label-leakage scan of the lab's indices |
| browser smoke test | `npm run e2e` (Edge locally, Chromium in CI) | pass at the Step 8 commit; the web app has not changed since |

## Structure and size

Measured with an AST script over `src/` (functions: body lines without the docstring;
nesting: `if`/`for`/`while`/`with`/`try`/`match`, an `elif` counted as its `if`).

| Rule | Limit | Result |
|---|---|---|
| McCabe complexity | 10 | enforced by ruff C901 (`max-complexity = 10`): no violation |
| Arguments per function | 6 | enforced by ruff PLR0913: no violation |
| Nesting depth | 3 | 0 functions over 3. One violation found and fixed in this audit: `AitEventLabelProvider._row_index` (depth 4) now uses `_alert_line_numbers` |
| Function length | about 30 lines | 1,294 functions; 11 between 31 and 41 lines, none longer. They build a record or render one result from many named fields (e.g. `tools/search.py:_render` 41, `tools/common.py:query_to_tool_result` 40). Splitting them would scatter one mapping |
| Class length | about 200 lines | 448 classes. **Exception:** `bootstrap/container.py:Container` (431 lines) is the composition root (ADR 0001): one factory method per adapter, the only place that creates concrete adapters. Splitting it would spread the wiring rule over several files. `strategies/session.py:TriageSession` is 224 lines, about the limit |
| Duplication | under 3 % | jscpd 4.3.0 (`npx jscpd@4 --min-tokens 50 --format python,typescript,tsx src web/src scripts tests`): 12 clones, 98 lines, **0.26 %** |
| Dead code | none | vulture 2.14 (`src tests scripts`, confidence 60). Removed: `OpenSearchGateway.delete_index` and the `JsonSchema` alias. The rest are false positives: Typer and FastAPI handlers registered by decorators, pydantic validators and settings fields, `__exit__` parameters, ctypes structure fields, enum members used from YAML |
| Bare `except` | none | 0 (`grep "except:"`) |
| `Any` without a reason | none | every `Any` in `src` has a comment saying why (YAML/JSON edges, OpenSearch documents) |
| Layering | ADR 0001 | import-linter 8/8, including "ground truth is unreachable from agent-facing and SIEM code" |
| Open for extension | registries | strategies (`StrategyRegistry`), tools (`ToolRegistry`), models (`config/models.yaml`), log parsers (parser table), label methods (`LabelProvider`), report sections (`ReportRegistry`) |

## Research integrity

| Check | Result |
|---|---|
| Test split untouched | no test-split run, no test sample (`config/test_sample.json` absent), no `test.lock`. `tb experiment test-sample` refuses without `--confirm-test` (exit 2), and the sample file is write-once |
| Labels never reach the SIEM or prompts | import contracts; leakage tests; prompt denylist test |
| Pre-registered analysis matches the code | `t1_confirmatory.yaml` and the `t1_confirmatory` comparisons in `config/reports.yaml` are checked against `docs/preregistration.md` by unit tests. Found in this audit: the reference-based comparison would have put H3 in the confirmatory Holm family and silently dropped the qwen3:1.7b pair. Fixed with explicit comparisons (ADR 0026 addendum) |
| Numbers regenerated, not typed | `tb report build --all` regenerates every report byte-identically at this commit |
| Gate changes | defect fixes only, each with a ledger citation (ADR 0023, checklist v2) |
| References | `paper/references.bib` holds only entries whose source was read (`docs/notes/paper_sources.md`); Holm 1979 and Efron 1979 are TODO-VERIFY |

## Security

Prompt injection: alert and tool text is delimited and neutralised. Adversarial tests show
that an obeying model still cannot dismiss: the gate forces ESCALATE (ADR 0025). Report
output is escaped for Markdown and LaTeX, with property tests. Ledger reads are confined to
the runs directory. Containers are pinned by digest, run as uid 1000, and the demo is
read-only with dropped capabilities. The dashboard API is read-only on 127.0.0.1, with
trusted hosts, strict CORS and security headers.

## Known gaps

1. Model experiments E0r, E3 and E5 have not run: memory (`docs/STATUS.md`).
2. The "after" latency numbers depend on E0r.
3. Web branch coverage is 82.85 %: above 80 %, but the error branches of a few
   components are only partly covered.
4. The paper has no related-work section yet (no reference read), and two statistics
   references are TODO-VERIFY.
