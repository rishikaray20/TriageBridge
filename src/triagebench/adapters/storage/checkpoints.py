"""File-backed `CheckpointStore`: one JSON file per namespace under `data/state/`."""

from __future__ import annotations

import json
import re
from pathlib import Path

_SAFE = re.compile(r"[^A-Za-z0-9_.-]+")


class JsonCheckpointStore:
    """Persists completed keys so that interrupted ingestion resumes where it stopped."""

    def __init__(self, directory: Path) -> None:
        """Store checkpoint files in `directory`."""
        self._directory = directory

    def is_done(self, namespace: str, key: str) -> bool:
        """True if `key` was marked done in `namespace`."""
        return key in self._load(namespace)

    def mark_done(self, namespace: str, key: str) -> None:
        """Record `key` as done, writing atomically."""
        keys = self._load(namespace)
        keys.add(key)
        path = self._path(namespace)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(sorted(keys), indent=0), encoding="utf-8")
        temporary.replace(path)

    def reset(self, namespace: str) -> None:
        """Forget every key in `namespace`."""
        self._path(namespace).unlink(missing_ok=True)

    def _path(self, namespace: str) -> Path:
        return self._directory / f"checkpoints-{_SAFE.sub('_', namespace)}.json"

    def _load(self, namespace: str) -> set[str]:
        path = self._path(namespace)
        if not path.exists():
            return set()
        return {str(item) for item in json.loads(path.read_text(encoding="utf-8"))}
