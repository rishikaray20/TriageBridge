"""JSONL ledger: file format, tamper detection, refusal to extend broken ledgers."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import pytest

from tests.contracts.ledger import ledger_entry
from triagebench.adapters.ledger.codec import FIELDS, decode_entry, encode_entry
from triagebench.adapters.ledger.jsonl import (
    JsonlLedgerFactory,
    JsonlLedgerReader,
    JsonlLedgerWriter,
    validate_run_id,
)
from triagebench.domain.errors import (
    ConfigurationError,
    ExternalServiceError,
    IntegrityError,
    NotFoundError,
)
from triagebench.domain.ledger import EntryKind

pytestmark = pytest.mark.unit


def _ledger(tmp_path: Path, entries: int = 3) -> Path:
    writer = JsonlLedgerFactory(tmp_path).open("run-1")
    for step in range(1, entries + 1):
        writer.append(ledger_entry(step=step))
    return Path(writer.location)


def _lines(path: Path) -> list[bytes]:
    return path.read_bytes().split(b"\n")[:-1]


def _write_lines(path: Path, lines: list[bytes]) -> None:
    path.write_bytes(b"".join(line + b"\n" for line in lines))


def _verify(path: Path) -> tuple[bool, int | None, str]:
    result = JsonlLedgerReader().verify(str(path))
    return result.valid, result.first_bad_line, result.reason


def test_file_layout_is_one_utf8_json_object_per_line(tmp_path: Path) -> None:
    path = _ledger(tmp_path, entries=2)
    assert path == tmp_path / "run-1.jsonl"
    content = path.read_bytes()
    assert b"\r\n" not in content
    assert content.endswith(b"\n")
    assert "✓".encode() in content  # ensure_ascii=False keeps unicode readable
    first = json.loads(_lines(path)[0])
    assert set(first) == FIELDS
    assert first["kind"] == "tool_call"
    assert first["timestamp"] == "2030-03-01T01:00:00+00:00"


@pytest.mark.parametrize(
    ("tamper", "bad_line", "reason"),
    [
        (lambda ls: [ls[0], ls[1].replace(b'"step":2', b'"step":7'), ls[2]], 2, "edited"),
        (lambda ls: [ls[0], ls[2]], 2, "deleted"),
        (lambda ls: [ls[0], ls[2], ls[1]], 2, "moved"),
        (lambda ls: [ls[1], ls[2]], 1, "genesis"),
        (lambda ls: [ls[0], ls[1], ls[2][:40]], 3, "unparseable"),
        (lambda ls: [ls[0], b"", ls[1], ls[2]], 2, "unparseable"),
    ],
    ids=["edited", "deleted", "reordered", "first-removed", "truncated-json", "blank-line"],
)
def test_verify_reports_first_bad_line(
    tmp_path: Path, tamper: Callable[[list[bytes]], list[bytes]], bad_line: int, reason: str
) -> None:
    path = _ledger(tmp_path)
    _write_lines(path, tamper(_lines(path)))
    valid, line, why = _verify(path)
    assert (valid, line) == (False, bad_line)
    assert reason in why


def test_rehashed_edit_breaks_the_next_link(tmp_path: Path) -> None:
    path = _ledger(tmp_path)
    lines = _lines(path)
    edited = decode_entry(lines[1])
    forged = ledger_entry(step=9).chained(edited.prev_hash)
    _write_lines(path, [lines[0], encode_entry(forged).rstrip(b"\n"), lines[2]])
    assert _verify(path)[:2] == (False, 3)


def test_missing_trailing_newline_is_a_truncated_write(tmp_path: Path) -> None:
    path = _ledger(tmp_path)
    path.write_bytes(path.read_bytes().rstrip(b"\n"))
    valid, line, reason = _verify(path)
    assert (valid, line) == (False, 3)
    assert "truncated" in reason


def test_wrong_schema_is_reported(tmp_path: Path) -> None:
    path = _ledger(tmp_path, entries=1)
    body = json.loads(_lines(path)[0])
    variants = [
        {**body, "extra": 1},
        {**body, "step": "1"},
        {**body, "latency_seconds": True},
        {**body, "kind": "nonsense"},
        [body],
    ]
    for variant in variants:
        _write_lines(path, [json.dumps(variant).encode()])
        assert _verify(path)[:2] == (False, 1)
        assert "unparseable" in _verify(path)[2]


def test_entries_names_the_unparseable_line(tmp_path: Path) -> None:
    path = _ledger(tmp_path, entries=2)
    _write_lines(path, [_lines(path)[0], b"\xff{not json"])
    with pytest.raises(IntegrityError, match="line 2"):
        list(JsonlLedgerReader().entries(str(path)))


def test_missing_ledger_is_not_found(tmp_path: Path) -> None:
    reader = JsonlLedgerReader()
    with pytest.raises(NotFoundError):
        reader.verify(str(tmp_path / "nope.jsonl"))
    with pytest.raises(NotFoundError):
        list(reader.entries(str(tmp_path / "nope.jsonl")))


def test_refuses_to_extend_a_broken_ledger(tmp_path: Path) -> None:
    path = _ledger(tmp_path)
    lines = _lines(path)
    _write_lines(path, [lines[0], lines[2]])
    with pytest.raises(IntegrityError, match="line 2"):
        JsonlLedgerFactory(tmp_path).open("run-1")


def test_refuses_foreign_entries_and_concurrent_changes(tmp_path: Path) -> None:
    writer = JsonlLedgerFactory(tmp_path).open("run-1")
    with pytest.raises(IntegrityError, match="run-2"):
        writer.append(ledger_entry("run-2"))
    other = JsonlLedgerFactory(tmp_path).open("run-1")
    other.append(ledger_entry(step=1))
    with pytest.raises(IntegrityError, match="changed on disk"):
        writer.append(ledger_entry(step=2))
    assert _verify(Path(writer.location))[0]


def test_write_failure_is_an_external_service_error(tmp_path: Path) -> None:
    writer = JsonlLedgerFactory(tmp_path).open("run-1")
    Path(writer.location).unlink()
    Path(writer.location).mkdir()
    with pytest.raises(ExternalServiceError):
        writer.append(ledger_entry())


def test_unreadable_ledger_is_an_external_service_error(tmp_path: Path) -> None:
    (tmp_path / "run-1.jsonl").mkdir()
    with pytest.raises(ExternalServiceError):
        JsonlLedgerReader().verify(str(tmp_path / "run-1.jsonl"))


def test_cannot_create_ledger_directory(tmp_path: Path) -> None:
    blocker = tmp_path / "runs"
    blocker.write_text("a file, not a directory", encoding="utf-8")
    with pytest.raises(ExternalServiceError):
        JsonlLedgerWriter(blocker / "run-1.jsonl", "run-1")


def test_decision_entries_round_trip_with_empty_tool(tmp_path: Path) -> None:
    writer = JsonlLedgerFactory(tmp_path).open("run-1")
    stored = writer.append(ledger_entry(kind=EntryKind.DECISION, data={}))
    assert list(JsonlLedgerReader().entries(writer.location)) == [stored]


@pytest.mark.parametrize(
    "run_id", ["20261203T101500Z-react-ab12", "a", "x.y-1_2", "A" * 128, "nul-1"]
)
def test_safe_run_ids(run_id: str) -> None:
    assert validate_run_id(run_id) == run_id


@pytest.mark.parametrize(
    "run_id",
    [
        "",
        ".hidden",
        "-x",
        "a/b",
        "a\\b",
        "..",
        "a..b",
        "x.",
        "NUL",
        "con.txt",
        "Com1",
        "a b",
        "qwen3:4b",
        "A" * 129,
        "été",
    ],
)
def test_unsafe_run_ids_are_refused(tmp_path: Path, run_id: str) -> None:
    with pytest.raises(ConfigurationError):
        JsonlLedgerFactory(tmp_path).open(run_id)


class TestConfinedReader:
    def test_reads_a_ledger_inside_the_root(self, tmp_path: Path) -> None:
        path = _ledger(tmp_path, entries=2)
        reader = JsonlLedgerReader(tmp_path)
        assert len(list(reader.entries(str(path)))) == 2
        assert reader.verify(str(path)).valid

    @pytest.mark.parametrize("escape", ["../outside.jsonl", "sub/../../outside.jsonl"])
    def test_refuses_traversal_out_of_the_root(self, tmp_path: Path, escape: str) -> None:
        root = tmp_path / "runs"
        root.mkdir()
        _ledger(tmp_path)  # a valid ledger outside the root must still be refused
        (tmp_path / "outside.jsonl").write_bytes((tmp_path / "run-1.jsonl").read_bytes())
        reader = JsonlLedgerReader(root)
        location = str(root / escape)
        with pytest.raises(IntegrityError, match="outside"):
            list(reader.entries(location))
        with pytest.raises(IntegrityError, match="outside"):
            reader.verify(location)

    def test_refuses_an_absolute_path_elsewhere(self, tmp_path: Path) -> None:
        root = tmp_path / "runs"
        root.mkdir()
        elsewhere = _ledger(tmp_path)
        with pytest.raises(IntegrityError, match="outside"):
            list(JsonlLedgerReader(root).entries(str(elsewhere.resolve())))
