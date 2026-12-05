from __future__ import annotations

import json
from pathlib import Path

import pytest

from triagebench.domain.errors import ExternalServiceError
from triagebench.evaluation.files import TextFileWriter

pytestmark = pytest.mark.unit


def test_writes_text_and_json_creating_directories(tmp_path: Path) -> None:
    writer = TextFileWriter()
    target = tmp_path / "results" / "exp" / "false_dismissals.md"
    assert writer.write_text(target, "# t\nline\n") == target
    assert target.read_bytes() == b"# t\nline\n"
    document = tmp_path / "sample.json"
    writer.write_json(document, {"b": 1, "a": [1]})
    assert json.loads(document.read_text(encoding="utf-8")) == {"a": [1], "b": 1}
    assert document.read_text(encoding="utf-8").endswith("}\n")


def test_unwritable_path_is_an_external_service_error(tmp_path: Path) -> None:
    blocker = tmp_path / "file"
    blocker.write_text("x", encoding="utf-8")
    with pytest.raises(ExternalServiceError):
        TextFileWriter().write_text(blocker / "child.md", "text")
