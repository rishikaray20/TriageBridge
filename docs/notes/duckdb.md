# DuckDB results store: verified API and behaviour

Checked 2026-12-05 for work package R (Phase 3, ADR 0018). Version: **duckdb 2.0.1** (from
`uv.lock`; see `docs/notes/dependencies.md` for the native import check).

Note: at the time of the check the project `.venv` did not contain duckdb although `uv.lock`
did; it was added with `uv pip install --python .venv/Scripts/python.exe duckdb==2.0.1`
(the locked version, nothing else changed). A `uv sync` gives the same result.

## API (source: `.venv/Lib/site-packages/_duckdb-stubs/__init__.pyi`, duckdb 2.0.1)

| Use | Signature / fact | Stub line |
|---|---|---|
| open | `connect(database: str \| Path = ":memory:", read_only: bool = False, config: dict \| None = None) -> DuckDBPyConnection` | 636-640 |
| statements | `DuckDBPyConnection.execute(query, parameters: object = None) -> DuckDBPyConnection` (`?` placeholders, list of values) | 220 |
| rows | `DuckDBPyConnection.fetchall() -> list[tuple[Any, ...]]` | 227 |
| close | `DuckDBPyConnection.close() -> None`; also `__enter__`/`__exit__` | 186, 172-173 |
| errors | `Error(Exception)`; `DatabaseError(Error)`; `IntegrityError(DatabaseError)`; `ConstraintException(IntegrityError)`; `OperationalError` -> `IOException` | 543, 167, 553, 164, 552 |

The package re-exports these names from the `_duckdb` extension module
(`duckdb/__init__.py`, `from _duckdb import (... Error, IntegrityError, ... connect ...)`).

## Behaviour checked by running it natively (Windows, Smart App Control on)

- `CREATE SEQUENCE IF NOT EXISTS s START 1` plus a column `DEFAULT nextval('s')` numbers
  inserts 1, 2, ... (the store orders `records()` by this column = insertion order).
- A `UNIQUE (experiment_id, config_id, alert_id, attempt)` violation raises
  `ConstraintException` (MRO: `ConstraintException -> IntegrityError -> DatabaseError ->
  Error`); the store maps it to the domain `IntegrityError`, other `duckdb.Error`s to
  `ExternalServiceError`.
- `TIMESTAMPTZ` values come back as aware `datetime`s in the session time zone using
  `zoneinfo` (no pytz needed). Without `SET TimeZone = 'UTC'` they came back in the machine
  zone (`Asia/Calcutta`); the store sets UTC on every connection, and `DecisionRecord`
  normalises to UTC anyway. Microseconds survive the round trip.
- Using a closed connection raises a `duckdb.Error` subclass (mapped to
  `ExternalServiceError`); `close()` twice is harmless.
- A non-DuckDB file opened as a database raises a `duckdb.Error` (mapped).
- **One writer process per file**: while one process holds the file open, a second
  process cannot open it, not even with `read_only=True` (`IOException: ... The process
  cannot access the file because it is being used`). A second connection in the same
  process works. Consequence: the dashboard/report must not hold the results file open
  while `tb experiment run` writes (or must read a copy / Parquet export).

## Schema (created on open, `IF NOT EXISTS`)

- `decisions`: `seq` + one column per `DecisionRecord` field (`decision`, `forced_cause` as
  their string values, `completed_at TIMESTAMPTZ`), unique per attempt.
- `environments`: `seq`, `experiment_id`, `run_id` (invocation id), `captured_at`,
  `git_sha`, `git_dirty`, `reproducibility_key`, and `capture_json` (the full
  `EnvironmentCapture.to_dict()`, so new capture fields need no migration).
