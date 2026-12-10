"""Append-only JSONL ledger: one file per run at `<runs_dir>/<run_id>.jsonl`.

Every entry is one UTF-8 JSON line ending in a newline (LF), chained to the previous entry by its
SHA-256 (`LedgerEntry.chained`). Each append opens the file, checks that nobody else changed
it, writes the line, flushes and fsyncs, and closes it again: about 1 to 3 ms per entry on
the development laptop, negligible next to a model call (`docs/notes/ledger_format.md`).
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from triagebench.adapters.ledger.codec import decode_entry, encode_entry
from triagebench.domain.errors import (
    ConfigurationError,
    ExternalServiceError,
    IntegrityError,
    NotFoundError,
)
from triagebench.domain.ledger import GENESIS_HASH, LedgerEntry, LedgerVerification

_RUN_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")
_WINDOWS_DEVICES = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{number}" for number in range(1, 10)}
    | {f"LPT{number}" for number in range(1, 10)}
)


def validate_run_id(run_id: str) -> str:
    """Return `run_id` if it is a safe file name on every platform.

    Allowed: 1 to 128 characters from `A-Z a-z 0-9 _ . -`, starting with a letter or digit,
    not ending with a dot, without `..`, and not a Windows device name such as `NUL`.

    Raises:
        ConfigurationError: If the run id is not a safe file name.
    """
    stem = run_id.split(".", 1)[0].upper()
    if (
        _RUN_ID.fullmatch(run_id) is None
        or run_id.endswith(".")
        or ".." in run_id
        or stem in _WINDOWS_DEVICES
    ):
        msg = f"run id {run_id!r} is not a safe file name (use letters, digits, _ . -)"
        raise ConfigurationError(msg)
    return run_id


@dataclass(frozen=True, slots=True)
class _Scan:
    """A verified ledger file: the verification result, its chain head and its size."""

    verification: LedgerVerification
    head: str
    size: int


def _read(path: Path) -> bytes:
    try:
        return path.read_bytes()
    except FileNotFoundError as error:
        msg = f"ledger {path} does not exist"
        raise NotFoundError(msg) from error
    except OSError as error:
        msg = f"cannot read ledger {path}: {error}"
        raise ExternalServiceError(msg) from error


def _split_lines(content: bytes) -> tuple[list[bytes], bool]:
    """Split into lines; the flag is False if the last line has no trailing newline."""
    if not content:
        return [], True
    lines = content.split(b"\n")
    complete = lines[-1] == b""
    if complete:
        lines.pop()
    return lines, complete


def _check_line(line: bytes, previous: str, number: int) -> tuple[str, str]:
    """Return (entry hash, problem); the problem is empty for a good line."""
    try:
        entry = decode_entry(line)
    except IntegrityError as error:
        return "", f"unparseable entry (edited or truncated): {error}"
    if entry.compute_hash() != entry.entry_hash:
        return "", "entry_hash does not match the entry's content (edited entry)"
    if entry.prev_hash != previous:
        if number == 1:
            return "", "first entry does not start from the genesis hash"
        return "", "prev_hash does not match the previous entry (line deleted, added or moved)"
    return entry.entry_hash, ""


def _scan(path: Path) -> _Scan:
    content = _read(path)
    lines, complete = _split_lines(content)
    location, previous = str(path), GENESIS_HASH
    for number, line in enumerate(lines, start=1):
        head, problem = _check_line(line, previous, number)
        if problem:
            failed = LedgerVerification(
                location, len(lines), valid=False, first_bad_line=number, reason=problem
            )
            return _Scan(failed, previous, len(content))
        previous = head
    if not complete:
        reason = "last line has no trailing newline (truncated write)"
        failed = LedgerVerification(
            location, len(lines), valid=False, first_bad_line=len(lines), reason=reason
        )
        return _Scan(failed, previous, len(content))
    return _Scan(LedgerVerification(location, len(lines), valid=True), previous, len(content))


class JsonlLedgerReader:
    """`LedgerReader` for JSONL ledger files (the location is the file path).

    With a `root`, every location must resolve inside it: ledger paths that come from the
    results store are data, and a stored `../../secret` must not be read (ADR 0025).
    """

    def __init__(self, root: Path | None = None) -> None:
        """Read any path, or with `root` only paths that resolve inside `root`."""
        self._root = root.resolve() if root is not None else None

    def entries(self, location: str) -> Iterator[LedgerEntry]:
        """Yield the stored entries in file order (without checking the chain).

        Raises:
            NotFoundError: If the file does not exist.
            IntegrityError: If a line cannot be parsed (the message names the line), or
                the location lies outside the root.
        """
        lines, _ = _split_lines(_read(self._confine(location)))
        for number, line in enumerate(lines, start=1):
            try:
                yield decode_entry(line)
            except IntegrityError as error:
                msg = f"{location} line {number}: {error}"
                raise IntegrityError(msg) from error

    def verify(self, location: str) -> LedgerVerification:
        """Recompute the hash chain and report the first bad line (1-based), if any.

        Raises:
            NotFoundError: If the file does not exist.
            IntegrityError: If the location lies outside the root.
        """
        return _scan(self._confine(location)).verification

    def _confine(self, location: str) -> Path:
        path = Path(location)
        if self._root is None:
            return path
        resolved = path.resolve()
        if not resolved.is_relative_to(self._root):
            msg = f"ledger path {location!r} is outside {self._root}"
            raise IntegrityError(msg)
        return resolved


class JsonlLedgerWriter:
    """`LedgerWriter` appending to one run's JSONL file."""

    def __init__(self, path: Path, run_id: str) -> None:
        """Open (creating if needed) the ledger at `path`, continuing its verified chain.

        Raises:
            IntegrityError: If the existing file fails verification.
            ExternalServiceError: If the file cannot be created or read.
        """
        self._path = path
        self._run_id = validate_run_id(run_id)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch(exist_ok=True)
        except OSError as error:
            msg = f"cannot create ledger {path}: {error}"
            raise ExternalServiceError(msg) from error
        scan = _scan(path)
        if not scan.verification.valid:
            found = scan.verification
            msg = f"refusing to append to broken ledger {path}: line {found.first_bad_line}: "
            raise IntegrityError(msg + found.reason)
        self._head = scan.head
        self._size = scan.size

    @property
    def location(self) -> str:
        """The ledger's file path."""
        return str(self._path)

    def append(self, entry: LedgerEntry) -> LedgerEntry:
        """Chain `entry` to the last entry, write it durably and return the stored entry.

        Raises:
            IntegrityError: If the entry belongs to another run or the file changed on disk
                since this writer last wrote to it.
            ExternalServiceError: If writing fails.
        """
        if entry.run_id != self._run_id:
            msg = f"entry of run {entry.run_id!r} cannot go into the ledger of {self._run_id!r}"
            raise IntegrityError(msg)
        stored = entry.chained(self._head)
        line = encode_entry(stored)
        self._write(line)
        self._head = stored.entry_hash
        self._size += len(line)
        return stored

    def _write(self, line: bytes) -> None:
        try:
            with self._path.open("ab") as handle:
                size = os.fstat(handle.fileno()).st_size
                if size == self._size:
                    handle.write(line)
                    handle.flush()
                    os.fsync(handle.fileno())
        except OSError as error:
            msg = f"cannot append to ledger {self._path}: {error}"
            raise ExternalServiceError(msg) from error
        if size != self._size:
            msg = f"ledger {self._path} changed on disk ({size} bytes, expected {self._size})"
            raise IntegrityError(msg)


class JsonlLedgerFactory:
    """`LedgerFactory` storing each run's ledger at `<runs_dir>/<run_id>.jsonl`."""

    def __init__(self, runs_dir: Path) -> None:
        """Keep ledgers in `runs_dir` (created on first use)."""
        self._runs_dir = runs_dir

    def path_for(self, run_id: str) -> Path:
        """The ledger file of `run_id`.

        Raises:
            ConfigurationError: If the run id is not a safe file name.
        """
        return self._runs_dir / f"{validate_run_id(run_id)}.jsonl"

    def open(self, run_id: str) -> JsonlLedgerWriter:
        """Open the run's ledger, continuing its chain if it exists.

        Raises:
            ConfigurationError: If the run id is not a safe file name.
            IntegrityError: If an existing ledger fails verification.
        """
        return JsonlLedgerWriter(self.path_for(run_id), run_id)
