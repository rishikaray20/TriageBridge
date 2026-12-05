"""A tiny file writer for evaluation outputs (Markdown reports, JSON documents)."""

from __future__ import annotations

import json
from pathlib import Path

from triagebench.domain.errors import ExternalServiceError


class TextFileWriter:
    """Writes UTF-8 text files (LF line endings), creating parent directories."""

    def write_text(self, path: Path, text: str) -> Path:
        """Write `text` to `path` and return the path.

        Raises:
            ExternalServiceError: If the file cannot be written.
        """
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("w", encoding="utf-8", newline="\n") as handle:
                handle.write(text)
        except OSError as error:
            msg = f"cannot write {path}: {error}"
            raise ExternalServiceError(msg) from error
        return path

    def write_json(self, path: Path, document: object) -> Path:
        """Write `document` as indented, key-sorted JSON with a trailing newline.

        Raises:
            ExternalServiceError: If the file cannot be written.
        """
        text = json.dumps(document, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
        return self.write_text(path, text)
