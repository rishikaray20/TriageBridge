# Windows Smart App Control and the quality gates

Observed 2026-12-02 on the Phase 1 machine (Windows 11 Home, Smart App Control on).

## Symptom

Smart App Control blocks unsigned native code that it has no reputation for:

- `mypy.exe` and mypy's mypyc-compiled modules (`*.pyd`), and `librt`;
- import-linter's Rust extension (`grimp._rustgrimp`);
- coverage's C tracer (`coverage.tracer`); coverage falls back to the pure-Python tracer;
- the `.exe` launchers that uv creates for console scripts (`lint-imports.exe`, `tb.exe`).

Pure-Python tools (pytest) and signed binaries (python.exe, uv.exe, docker) work.

## What we do

- Gates run in Linux, in the `dev` compose service (image `astral/uv:0.13.8-python3.12-trixie-slim`,
  separate virtualenv in a named volume):

  ```
  docker compose --profile dev run --rm dev scripts/gates.sh
  ```

  From Git Bash, prefix with `MSYS_NO_PATHCONV=1` so paths are not rewritten. CI runs the
  same script.
- The CLI runs natively as `uv run python -m triagebench ...` (no `.exe` launcher).
- Unit tests also run natively: `uv run python -m pytest -m unit`.

## Rejected

- Turning Smart App Control off: it is a system setting and cannot be turned back on without
  reinstalling Windows. Not ours to change.
- Installing mypy and others from source without compiled extensions (`--no-binary`): it
  worked for some packages but made the lockfile platform-specific and slow; reverted.
