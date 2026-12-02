# 0002. Python toolchain and quality gates

Date: 2026-12-02. Status: accepted.

## Context

The code is research software that reviewers will read and others will reuse. Gates must be
fast and run identically locally and in CI.

## Decision

- Python 3.12, `uv` for environments and the lockfile, `src/` layout, package `triagebench`.
- ruff for lint and format. Rule sets include E, W, F, I, B, UP, SIM, RET, PL, N, ANN, S, PT,
  C90 and D (Google docstring convention); max McCabe complexity 10. The full list is in
  `pyproject.toml`. `TC` (move imports into `TYPE_CHECKING` blocks) is deliberately not
  enabled: with `from __future__ import annotations` it flags nearly every domain import and
  makes runtime imports depend on annotation use, which hurts readability for no gain here.
- mypy `--strict` over `src/` and `tests/`.
- pytest with markers `unit`, `integration`, `slow`; coverage >= 85 % on `domain` and
  `application`, measured on the unit run.
- import-linter contracts (ADR 0001).
- pre-commit runs ruff, ruff-format, mypy, import-linter and the unit tests as local hooks
  (`uv run ...`), so hook versions come from `uv.lock`, plus a hook that refuses `data/` and
  `*.sqlite` files.
- `scripts/gates.sh` is the single entry point for gates (`static`, `integration`, `all`); CI
  runs exactly that script.
- Runtime libraries: pydantic v2 and pydantic-settings (edges only), structlog (JSON logs),
  Typer (CLI), PyYAML, opensearch-py, httpx (downloads). Ground truth is stored in SQLite from
  the standard library, which avoids a Parquet dependency.

Versions were checked on PyPI on 2026-12-02 (`docs/notes/dependencies.md`) and are pinned by
`uv.lock`.

## Consequences

Strict typing and docstring rules slow down first drafts but keep technical debt low.

On the Phase 1 development machine, Windows Smart App Control blocks the unsigned native
binaries of mypy (mypyc), import-linter (grimp), coverage's C tracer and uv's console-script
launchers. The gates therefore run in Linux, in the `dev` compose service
(`docker compose --profile dev run --rm dev scripts/gates.sh`), which is also what CI runs.
The CLI runs natively as `uv run python -m triagebench`. Details and the rejected
workarounds are in `docs/notes/windows-smart-app-control.md`.
