"""In-memory ledger fakes (they honour the ledger contract suite)."""

from __future__ import annotations

from collections.abc import Iterator

from triagebench.domain.ledger import GENESIS_HASH, LedgerEntry, LedgerVerification


class InMemoryLedger:
    """`LedgerWriter` that keeps chained entries in a list."""

    def __init__(self, location: str = "memory://ledger") -> None:
        """Start an empty chain."""
        self._location = location
        self.entries: list[LedgerEntry] = []

    @property
    def location(self) -> str:
        """A pseudo location."""
        return self._location

    def append(self, entry: LedgerEntry) -> LedgerEntry:
        """Chain and store the entry."""
        previous = self.entries[-1].entry_hash if self.entries else GENESIS_HASH
        stored = entry.chained(previous)
        self.entries.append(stored)
        return stored


class InMemoryLedgerStore:
    """`LedgerFactory` and `LedgerReader` over in-memory ledgers keyed by run id."""

    def __init__(self) -> None:
        """Start without ledgers."""
        self.ledgers: dict[str, InMemoryLedger] = {}

    def open(self, run_id: str) -> InMemoryLedger:
        """Return the run's ledger, creating it on first use."""
        return self.ledgers.setdefault(run_id, InMemoryLedger(f"memory://{run_id}"))

    def entries(self, location: str) -> Iterator[LedgerEntry]:
        """Yield the entries of the ledger at `location`."""
        yield from self._by_location(location).entries

    def verify(self, location: str) -> LedgerVerification:
        """Recompute the chain."""
        previous = GENESIS_HASH
        entries = self._by_location(location).entries
        for number, entry in enumerate(entries, start=1):
            if entry.prev_hash != previous or entry.compute_hash() != entry.entry_hash:
                return LedgerVerification(location, len(entries), False, number, "hash mismatch")
            previous = entry.entry_hash
        return LedgerVerification(location, len(entries), True)

    def _by_location(self, location: str) -> InMemoryLedger:
        for ledger in self.ledgers.values():
            if ledger.location == location:
                return ledger
        return InMemoryLedger(location)
