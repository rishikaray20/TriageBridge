"""SQLite `GroundTruthRepository` under `data/ground_truth/` (never in the SIEM)."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable, Iterator
from contextlib import closing
from pathlib import Path

from triagebench.domain.ground_truth import GroundTruthLabel

_SCHEMA = """
CREATE TABLE IF NOT EXISTS labels (
    method_version TEXT NOT NULL,
    alert_id TEXT NOT NULL,
    scenario_id TEXT NOT NULL,
    is_attack INTEGER NOT NULL CHECK (is_attack IN (0, 1)),
    attack_step TEXT,
    technique TEXT,
    label_source TEXT NOT NULL,
    PRIMARY KEY (method_version, alert_id)
);
CREATE INDEX IF NOT EXISTS labels_by_scenario ON labels (method_version, scenario_id);
"""
_COLUMNS = "alert_id, scenario_id, is_attack, label_source, method_version, attack_step, technique"


class SqliteGroundTruthRepository:
    """Stores one row per (labelling method, alert)."""

    def __init__(self, path: Path) -> None:
        """Open (and create if needed) the database at `path`."""
        self._path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as connection, connection:
            connection.executescript(_SCHEMA)

    def save_labels(self, labels: Iterable[GroundTruthLabel]) -> int:
        """Insert or replace labels in one transaction."""
        rows = [
            (
                label.labelling_method_version,
                label.alert_id,
                label.scenario_id,
                int(label.is_attack),
                label.attack_step,
                label.technique,
                label.label_source,
            )
            for label in labels
        ]
        with closing(self._connect()) as connection, connection:
            connection.executemany(
                "INSERT OR REPLACE INTO labels (method_version, alert_id, scenario_id, is_attack,"
                " attack_step, technique, label_source) VALUES (?, ?, ?, ?, ?, ?, ?)",
                rows,
            )
        return len(rows)

    def get_label(self, method_version: str, alert_id: str) -> GroundTruthLabel | None:
        """Return one label or None."""
        with closing(self._connect()) as connection:
            row = connection.execute(
                f"SELECT {_COLUMNS} FROM labels WHERE method_version = ? AND alert_id = ?",  # noqa: S608 - constant column list
                (method_version, alert_id),
            ).fetchone()
        return _to_label(row) if row else None

    def iter_labels(self, method_version: str, scenario_id: str) -> Iterator[GroundTruthLabel]:
        """Yield labels of one method and scenario ordered by alert id."""
        with closing(self._connect()) as connection:
            cursor = connection.execute(
                f"SELECT {_COLUMNS} FROM labels WHERE method_version = ? AND scenario_id = ?"  # noqa: S608 - constant column list
                " ORDER BY alert_id",
                (method_version, scenario_id),
            )
            for row in cursor:
                yield _to_label(row)

    def delete_labels(self, method_version: str, scenario_id: str) -> int:
        """Delete labels of one method and scenario."""
        with closing(self._connect()) as connection, connection:
            cursor = connection.execute(
                "DELETE FROM labels WHERE method_version = ? AND scenario_id = ?",
                (method_version, scenario_id),
            )
            return cursor.rowcount

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self._path)


def _to_label(row: tuple[str, str, int, str, str, str | None, str | None]) -> GroundTruthLabel:
    alert_id, scenario_id, is_attack, source, method, step, technique = row
    return GroundTruthLabel(
        alert_id=alert_id,
        scenario_id=scenario_id,
        is_attack=bool(is_attack),
        label_source=source,
        labelling_method_version=method,
        attack_step=step,
        technique=technique,
    )
