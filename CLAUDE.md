# CLAUDE.md: working on TriageBench-Local

Research software for an arXiv paper: can small local LLM agents triage SOC alerts without
silently dismissing attacks? Read `README.md`, `docs/architecture.md`, `docs/agent_design.md` and `docs/adr/` first.

## Non-negotiables

- **Zero cost, local only.** No paid APIs, cloud accounts or sending data to third parties.
  The system is decision support for analysts, never autonomous alert closure.
- **Never guess.** Before writing code that depends on a dataset format, a library API, a
  Docker image tag or an action version, verify it (real files, docs, registries) and record
  what you verified, with sources, in `docs/notes/`.
- **Labels never reach the SIEM.** Ground truth lives in `adapters/ground_truth` and SQLite
  only. Do not weaken the import-linter contracts or the leakage tests (ADR 0009).
- **Do not install system packages or change system settings** without asking. Ask before
  downloading more than 10 GB in total.
- **Frozen splits.** Do not change `config/splits.yaml` or the manifest without
  `--allow-split-change` and a recorded reason.
- Commit only when all gates are green, one conventional commit per milestone
  (`feat:`, `fix:`, `docs:`, `test:`, `build:`, `ci:`, `refactor:`, `chore:`).

## Architecture rules (ADR 0001)

- Layers: `domain` < `ports` < `application` < `adapters` / `evaluation` < `bootstrap` <
  `interfaces/cli`. Dependencies point inwards; import-linter enforces 8 contracts. The
  eighth proves that no tool, strategy, run service, model, prompt or ledger code can
  import ground truth (labels reach only `evaluation` and the data-building services).
- `domain`: standard library only. Frozen dataclasses with `slots=True`; invariants in
  `__post_init__`, raising `InvariantViolationError`. Datetimes are timezone-aware UTC.
- `ports`: `typing.Protocol`s, no I/O imports.
- `application`: use cases that depend on ports only; no I/O libraries.
- `adapters`: implement ports; translate library exceptions to domain errors
  (`ExternalServiceError`, `IntegrityError`, `NotFoundError`, `ConfigurationError`).
- pydantic only at the edges (config files, settings, and the LLM edge: tool argument
  schemas and model output schemas, ADR 0013). Never in the domain.
- `bootstrap/container.py` is the only place that creates concrete adapters.
- Open for extension: new log formats are new `LogParser`s in the parser table; new label
  methods are new `LabelProvider`s with a new method version.

## Agents and prompts (Phase 2, ADR 0012-0017)

- Every prompt is a versioned Jinja2 template under `prompts/`; never prompt text in Python.
  The `name@version` goes into every ledger entry. Changing a template's text means a new
  version file, and the golden files must be regenerated on purpose.
- Prompts never contain dataset names, scenario names, attack-step names or anything
  derived from labels; a denylist test scans every rendered prompt.
- Failures are data: model errors, invalid JSON (one repair retry), unknown tools and
  invalid arguments are recorded in the ledger and end in a forced ESCALATE, never a crash.
- Tools see only the time horizon around the alert (default 24 h back, 1 h ahead) and
  depend only on `TelemetryQuery`, `CoverageInspector`, `AlertSearch`, `AssetDirectory`.
- The evidence-sufficiency gate is plain code. `config/checklists.yaml` is versioned and
  owner-reviewed; change it only with a new `version`.
- New strategies, tools and model backends are new classes registered in their registry
  (`StrategyRegistry`, `ToolRegistry`, `config/models.yaml`); existing classes stay closed.
- Phase 2 runs touch the dev split only (`tb triage` refuses test alerts); baselines train
  and tune on dev scenarios only (ADR 0016).

## Experiments and evaluation (Phase 3, ADR 0017-0020)

- Experiments are YAML specs in `experiments/`; the experiment id is the spec's content
  hash, so editing a spec starts a new experiment. Results go to the DuckDB store
  (`data/results/results.duckdb`), one `DecisionRecord` per attempt, never with labels.
- `tb experiment estimate` first; over 8 hours, ask the owner and propose a reduced matrix.
  The runner resumes, retries infrastructure failures (`ForcedCause.INFRASTRUCTURE`) and
  captures the environment (git, uv.lock, model digests, prompt and config hashes).
- `evaluation/` is the only runtime package that reads labels. Every metric has a
  hand-computed fixture and property tests; `docs/metrics.md` shows the arithmetic.
- Test split: only after the owner approves `docs/preregistration.md`; runs need
  `--confirm-test` and are checked against `results/<exp>/test.lock` (post-hoc otherwise).
- Every number in `results/` and the paper is regenerated from the stores; none by hand.

## Final build rules (ADR 0021-0027)

- Run `tb env doctor` before any model run; the runner refuses a failing doctor. Never pass
  `--force` to get numbers: budget- or server-forced escalations bias FNR.
- Report system-forced decisions (budget, server, parse, internal) separately; never count
  them as model decisions.
- Alert and telemetry text is untrusted: it enters prompts only inside the delimited block
  of `common/alert` and `common/tool_result`, after `neutralize()`. Report output goes through
  `evaluation/escape.py` (Markdown, code spans, LaTeX). Ledger paths stay confined to the
  runs directory.
- Gate changes are defect fixes with a ledger citation, an ADR and a new checklist version,
  never a loosening to raise dismissals.
- New report tables and figures are new `TableSection`/`FigureSection` classes in the
  report registry. Figures use the validated palette and markers, and write no metadata.
- The dashboard API is read-only (GET and HEAD), binds 127.0.0.1, and keeps the security
  headers, trusted hosts and strict CORS. React code never uses `dangerouslySetInnerHTML`.
- Images are pinned by tag and digest and run as uid 1000. Verify every new tag or action
  version on its registry and record it in `docs/notes/`.
- The test sample is built once with `tb experiment test-sample --confirm-test`, only after
  the owner approves the pre-registration in chat.

## Code standards

- Python 3.12, `uv`, `src/` layout. ruff strict (see `pyproject.toml`; Google docstrings),
  `mypy --strict` over `src` and `tests`.
- Functions under about 30 lines, McCabe complexity <= 10, at most 6 arguments.
- Docstrings on public modules, classes and functions.
- No `Any` without a comment saying why.
- Logging: structlog JSON with `run_id` and `component`; no `print` outside the CLI.
- Configuration: `config/default.yaml` plus `TB_*` environment variables
  (`TB_SECTION__FIELD`); dataset facts in `config/datasets/ait.yaml`.
- Absolute imports only.
- Nesting depth at most 3; classes about 200 lines (the composition root `Container` is the
  documented exception); no dead code, no bare `except`; duplication under 3 % (jscpd).
- Web (`web/`): TypeScript strict, ESLint (`max-depth` 3, complexity 10), Prettier, Vitest
  coverage at least 80 %, API types generated by openapi-typescript from
  `tb dashboard openapi`.

## Tests

- Markers: `unit` (fast, no I/O beyond `tmp_path`), `integration` (live OpenSearch),
  `slow` (real downloaded data). Every test module sets `pytestmark`.
- Coverage >= 85 % on `domain` and `application` (unit run).
- Unit tests use synthetic data only (ADR 0008): `tests/builders.py`, `tests/fakes*.py`
  (`fakes_llm.py` has the scripted `FakeChatModel`, `fakes_tools.py` the telemetry and alert
  fakes, `fakes_ledger.py` the in-memory ledger), `tests/unit/adapters/ait_fixture.py`.
  Fakes must pass the contract suites in `tests/contracts`.
- Marker `llm`: needs a running Ollama with the smallest configured model (slow).
- Integration tests use a random index prefix and clean up; they never touch the lab's real
  indices except the read-only leakage scan.

## Running things

On this Windows machine, Smart App Control blocks native tool binaries
(`docs/notes/windows-smart-app-control.md`). Use:

```
docker compose up -d opensearch                                   # lab
docker compose --profile dev run --rm dev scripts/gates.sh        # static gates (Linux)
docker compose --profile dev run --rm dev scripts/gates.sh integration
uv run python -m pytest -m unit                                   # native unit tests
uv run python -m triagebench --help                               # CLI (not tb.exe)
uv run python -m triagebench triage one --alert-id X --strategy react --model llama3.2:3b
uv run python -m triagebench ledger verify data/runs/<run_id>.jsonl
uv run python -m triagebench experiment estimate --spec experiments/e4_classical.yaml
uv run python -m triagebench experiment run --spec experiments/e4_classical.yaml
uv run python -m triagebench report metrics --spec experiments/e4_classical.yaml
```

Ollama runs natively (`http://localhost:11434`). LightGBM works natively; scikit-learn does
not (Smart App Control blocks scipy DLLs). Memory is tight (7.7 GB): run one model at a time
and keep the OpenSearch heap small while models run.

From Git Bash prefix docker commands with `MSYS_NO_PATHCONV=1`.

Where each gate runs on this machine: ruff, mypy, import-linter and the unit suite run in
the `dev` container (Smart App Control blocks mypy's and import-linter's native binaries).
The security gate (`bash scripts/gates.sh security`) runs natively, because detect-secrets
hangs on the container's bind mount. The web checks and Playwright (Edge channel) run
natively. Long runs: `scripts/run_detached.ps1 -Spec <spec>` (resumable). Do not stop
user applications to free memory; ask the owner.
