# CLAUDE.md: working on TriageBench-Local

Research software for an arXiv paper: can small local LLM agents triage SOC alerts without
silently dismissing attacks? Read `README.md`, `docs/architecture.md` and `docs/adr/` first.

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
  `interfaces/cli`. Dependencies point inwards; import-linter enforces 7 contracts.
- `domain`: standard library only. Frozen dataclasses with `slots=True`; invariants in
  `__post_init__`, raising `InvariantViolationError`. Datetimes are timezone-aware UTC.
- `ports`: `typing.Protocol`s, no I/O imports.
- `application`: use cases that depend on ports only; no I/O libraries.
- `adapters`: implement ports; translate library exceptions to domain errors
  (`ExternalServiceError`, `IntegrityError`, `NotFoundError`, `ConfigurationError`).
- pydantic only at the edges (config files, settings). Never in the domain.
- `bootstrap/container.py` is the only place that creates concrete adapters.
- Open for extension: new log formats are new `LogParser`s in the parser table; new label
  methods are new `LabelProvider`s with a new method version.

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

## Tests

- Markers: `unit` (fast, no I/O beyond `tmp_path`), `integration` (live OpenSearch),
  `slow` (real downloaded data). Every test module sets `pytestmark`.
- Coverage >= 85 % on `domain` and `application` (unit run).
- Unit tests use synthetic data only (ADR 0008): `tests/builders.py`, `tests/fakes.py`,
  `tests/unit/adapters/ait_fixture.py`. Fakes must pass the contract suites in
  `tests/contracts`.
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
```

From Git Bash prefix docker commands with `MSYS_NO_PATHCONV=1`.
