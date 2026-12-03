"""Ports for the append-only investigation ledger."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Protocol

from triagebench.domain.ledger import LedgerEntry, LedgerVerification


class LedgerWriter(Protocol):
    """Appends hash-chained entries to one run's ledger."""

    @property
    def location(self) -> str:
        """Where the ledger is stored (a file path for the JSONL adapter)."""
        ...

    def append(self, entry: LedgerEntry) -> LedgerEntry:
        """Chain `entry` to the previous one, store it and return the stored entry."""
        ...


class LedgerFactory(Protocol):
    """Opens the ledger of a run (one per run id)."""

    def open(self, run_id: str) -> LedgerWriter:
        """Return a writer for `run_id`, continuing the chain if the ledger exists."""
        ...


class LedgerReader(Protocol):
    """Reads and verifies stored ledgers (Phase 3 evaluation reads runs through this)."""

    def entries(self, location: str) -> Iterator[LedgerEntry]:
        """Yield the stored entries in order."""
        ...

    def verify(self, location: str) -> LedgerVerification:
        """Recompute the hash chain and report the first broken entry, if any."""
        ...
