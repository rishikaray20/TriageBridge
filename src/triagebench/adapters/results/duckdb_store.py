"""DuckDB `ResultsStore`: append-only tables `decisions` and `environments` (ADR 0018).

One row per `DecisionRecord` attempt (unique per experiment, config, alert and attempt) and
one per environment capture. A sequence column keeps insertion order. Timestamps are
`TIMESTAMPTZ` read back in a UTC session; the full capture is also kept as JSON so new
fields never need a migration. Library errors become `ExternalServiceError` (or
`IntegrityError` for a constraint violation such as a duplicate attempt).
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from types import TracebackType
from typing import Self

import duckdb

from triagebench.domain.errors import ExternalServiceError, IntegrityError
from triagebench.domain.experiment import DecisionRecord, EnvironmentCapture
from triagebench.domain.triage import ForcedCause, TriageDecision

_SCHEMA = (
    "SET TimeZone = 'UTC'",
    "CREATE SEQUENCE IF NOT EXISTS decisions_seq START 1",
    "CREATE SEQUENCE IF NOT EXISTS environments_seq START 1",
    """CREATE TABLE IF NOT EXISTS decisions (
        seq BIGINT NOT NULL DEFAULT nextval('decisions_seq'),
        experiment_id VARCHAR NOT NULL, config_id VARCHAR NOT NULL,
        config_label VARCHAR NOT NULL, alert_id VARCHAR NOT NULL,
        scenario_id VARCHAR NOT NULL, strategy VARCHAR NOT NULL, model VARCHAR NOT NULL,
        seed BIGINT NOT NULL, decision VARCHAR NOT NULL,
        completed_at TIMESTAMPTZ NOT NULL, temperature DOUBLE,
        forced BOOLEAN NOT NULL, forced_cause VARCHAR, gate_triggered BOOLEAN NOT NULL,
        steps INTEGER NOT NULL, tool_calls INTEGER NOT NULL, tool_errors INTEGER NOT NULL,
        argument_repairs INTEGER NOT NULL, prompt_tokens BIGINT NOT NULL,
        completion_tokens BIGINT NOT NULL, seconds DOUBLE NOT NULL,
        parse_failures INTEGER NOT NULL, score DOUBLE, run_id VARCHAR NOT NULL,
        ledger_path VARCHAR NOT NULL, attempt INTEGER NOT NULL, post_hoc BOOLEAN NOT NULL,
        UNIQUE (experiment_id, config_id, alert_id, attempt)
    )""",
    """CREATE TABLE IF NOT EXISTS environments (
        seq BIGINT NOT NULL DEFAULT nextval('environments_seq'),
        experiment_id VARCHAR NOT NULL, run_id VARCHAR NOT NULL,
        captured_at TIMESTAMPTZ NOT NULL, git_sha VARCHAR NOT NULL,
        git_dirty BOOLEAN NOT NULL, reproducibility_key VARCHAR NOT NULL,
        capture_json VARCHAR NOT NULL
    )""",
)

_FIELDS = (
    "experiment_id",
    "config_id",
    "config_label",
    "alert_id",
    "scenario_id",
    "strategy",
    "model",
    "seed",
    "decision",
    "completed_at",
    "temperature",
    "forced",
    "forced_cause",
    "gate_triggered",
    "steps",
    "tool_calls",
    "tool_errors",
    "argument_repairs",
    "prompt_tokens",
    "completion_tokens",
    "seconds",
    "parse_failures",
    "score",
    "run_id",
    "ledger_path",
    "attempt",
    "post_hoc",
)
_COLUMNS = ", ".join(_FIELDS)
_MARKS = ", ".join("?" * len(_FIELDS))
# Built from the fixed column names above, never from input: values are bound parameters.
_INSERT_DECISION = f"INSERT INTO decisions ({_COLUMNS}) VALUES ({_MARKS})"  # noqa: S608
_BY_EXPERIMENT = "FROM decisions WHERE experiment_id = ? ORDER BY seq"
_SELECT_DECISIONS = f"SELECT {_COLUMNS} {_BY_EXPERIMENT}"
_INSERT_ENVIRONMENT = (
    "INSERT INTO environments (experiment_id, run_id, captured_at, git_sha, git_dirty, "
    "reproducibility_key, capture_json) VALUES (?, ?, ?, ?, ?, ?, ?)"
)
_SELECT_ENVIRONMENTS = "SELECT capture_json FROM environments WHERE experiment_id = ? ORDER BY seq"
_SELECT_RUN_ENVIRONMENTS = (
    "SELECT run_id, capture_json FROM environments WHERE experiment_id = ? ORDER BY seq"
)
_SELECT_EXPERIMENTS = (
    "SELECT experiment_id FROM decisions UNION SELECT experiment_id FROM environments "
    "ORDER BY experiment_id"
)


def _row(record: DecisionRecord) -> list[object]:
    values: list[object] = [getattr(record, name) for name in _FIELDS]
    values[_FIELDS.index("decision")] = str(record.decision)
    cause = record.forced_cause
    values[_FIELDS.index("forced_cause")] = str(cause) if cause is not None else None
    return values


def _record(row: Sequence[object]) -> DecisionRecord:
    values = dict(zip(_FIELDS, row, strict=True))
    values["decision"] = TriageDecision(str(values["decision"]))
    cause = values["forced_cause"]
    values["forced_cause"] = ForcedCause(str(cause)) if cause is not None else None
    return DecisionRecord(**values)  # type: ignore[arg-type]  # columns mirror the fields


def _capture(text: str) -> EnvironmentCapture:
    body = json.loads(text)
    body["captured_at"] = datetime.fromisoformat(body["captured_at"])
    return EnvironmentCapture(**body)


class DuckDbResultsStore:
    """`ResultsStore` in one DuckDB file (created with its tables on open)."""

    def __init__(self, path: Path) -> None:
        """Open or create the database at `path` (`:memory:` is allowed for tests).

        Raises:
            ExternalServiceError: If the file cannot be opened (for example locked by
                another process) or the schema cannot be created.
        """
        self._path = path
        try:
            if str(path) != ":memory:":
                path.parent.mkdir(parents=True, exist_ok=True)
            self._connection = duckdb.connect(str(path))
            for statement in _SCHEMA:
                self._connection.execute(statement)
        except (duckdb.Error, OSError) as error:
            msg = f"cannot open results store {path}: {error}"
            raise ExternalServiceError(msg) from error

    def __enter__(self) -> Self:
        """Use the store as a context manager."""
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """Close the connection."""
        self.close()

    def close(self) -> None:
        """Close the connection (idempotent)."""
        try:
            self._connection.close()
        except duckdb.Error as error:
            msg = f"cannot close results store {self._path}: {error}"
            raise ExternalServiceError(msg) from error

    def append(self, record: DecisionRecord) -> None:
        """Insert one record.

        Raises:
            IntegrityError: If this (experiment, config, alert, attempt) is already stored.
            ExternalServiceError: If DuckDB fails.
        """
        self._execute(_INSERT_DECISION, _row(record))

    def records(self, experiment_id: str) -> tuple[DecisionRecord, ...]:
        """Every attempt of `experiment_id` in insertion order."""
        rows = self._fetch(_SELECT_DECISIONS, [experiment_id])
        return tuple(_record(row) for row in rows)

    def experiments(self) -> tuple[str, ...]:
        """Experiment ids with at least one record or capture, sorted."""
        return tuple(str(row[0]) for row in self._fetch(_SELECT_EXPERIMENTS, []))

    def save_environment(
        self, experiment_id: str, run_id: str, capture: EnvironmentCapture
    ) -> None:
        """Insert one environment capture."""
        params: list[object] = [
            experiment_id,
            run_id,
            capture.captured_at,
            capture.git_sha,
            capture.git_dirty,
            capture.reproducibility_key(),
            json.dumps(capture.to_dict(), sort_keys=True),
        ]
        self._execute(_INSERT_ENVIRONMENT, params)

    def environments(self, experiment_id: str) -> tuple[EnvironmentCapture, ...]:
        """Captures of `experiment_id` in insertion order."""
        rows = self._fetch(_SELECT_ENVIRONMENTS, [experiment_id])
        return tuple(_capture(str(row[0])) for row in rows)

    def environments_by_run(self, experiment_id: str) -> dict[str, EnvironmentCapture]:
        """Captures of `experiment_id` keyed by invocation id (later rows win)."""
        rows = self._fetch(_SELECT_RUN_ENVIRONMENTS, [experiment_id])
        return {str(row[0]): _capture(str(row[1])) for row in rows}

    def _execute(self, sql: str, params: list[object]) -> None:
        try:
            self._connection.execute(sql, params)
        except duckdb.ConstraintException as error:
            msg = f"results store {self._path} refused a row: {error}"
            raise IntegrityError(msg) from error
        except duckdb.Error as error:
            msg = f"results store {self._path} failed: {error}"
            raise ExternalServiceError(msg) from error

    def _fetch(self, sql: str, params: list[object]) -> list[tuple[object, ...]]:
        try:
            return list(self._connection.execute(sql, params).fetchall())
        except duckdb.Error as error:
            msg = f"results store {self._path} failed: {error}"
            raise ExternalServiceError(msg) from error
