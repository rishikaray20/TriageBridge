"""Behaviour every ledger implementation (factory, writer, reader) must show."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone

from triagebench.domain.ledger import GENESIS_HASH, EntryKind, LedgerEntry
from triagebench.ports.ledger import LedgerFactory, LedgerReader

T0 = datetime(2030, 3, 1, 1, tzinfo=UTC)


def ledger_entry(
    run_id: str = "run-1",
    step: int = 1,
    *,
    kind: EntryKind = EntryKind.TOOL_CALL,
    alert_id: str = "a-1",
    at: datetime = T0,
    data: dict[str, object] | None = None,
) -> LedgerEntry:
    """A synthetic tool-call entry with JSON arguments, unicode text and nested data."""
    return LedgerEntry(
        run_id=run_id,
        alert_id=alert_id,
        strategy="react",
        model="tiny:1b",
        prompt_template_version="react@1",
        step=step,
        kind=kind,
        timestamp=at,
        tool="search_events" if kind is EntryKind.TOOL_CALL else "",
        arguments={"host": "web-1", "limit": 20, "fields": ["source.ip", "user.name"]},
        status="hit",
        summary="search_events: hit rows=3 ✓ ümläut",
        prompt_tokens=120,
        completion_tokens=45,
        latency_seconds=1.25,
        data=data if data is not None else {"cited": [1, 3], "nested": {"ok": True, "n": None}},
    )


class LedgerContract:
    """Subclass and provide `factory` and `reader` fixtures over the same storage."""

    def test_new_ledger_is_empty_and_valid(
        self, factory: LedgerFactory, reader: LedgerReader
    ) -> None:
        ledger = factory.open("run-1")
        result = reader.verify(ledger.location)
        assert (result.valid, result.entries, result.first_bad_line) == (True, 0, None)
        assert list(reader.entries(ledger.location)) == []

    def test_first_entry_starts_from_genesis(self, factory: LedgerFactory) -> None:
        stored = factory.open("run-1").append(ledger_entry())
        assert stored.prev_hash == GENESIS_HASH
        assert stored.entry_hash == stored.compute_hash()
        assert len(stored.entry_hash) == 64

    def test_entries_round_trip(self, factory: LedgerFactory, reader: LedgerReader) -> None:
        ledger = factory.open("run-1")
        plus_one = timezone(timedelta(hours=1))
        written = [
            ledger.append(ledger_entry(step=1, at=datetime(2030, 3, 1, 2, tzinfo=plus_one))),
            ledger.append(ledger_entry(step=2, kind=EntryKind.DECISION, data={"x": [1.5, "é"]})),
        ]
        read = list(reader.entries(ledger.location))
        assert read == written
        assert read[0].timestamp == T0
        assert read[0].timestamp.utcoffset() == timedelta(0)
        assert dict(read[1].data) == {"x": (1.5, "é")}

    def test_chain_links_and_verifies(self, factory: LedgerFactory, reader: LedgerReader) -> None:
        ledger = factory.open("run-1")
        stored = [ledger.append(ledger_entry(step=step)) for step in range(1, 4)]
        assert [entry.prev_hash for entry in stored[1:]] == [e.entry_hash for e in stored[:-1]]
        result = reader.verify(ledger.location)
        assert (result.valid, result.entries, result.location) == (True, 3, ledger.location)

    def test_reopen_continues_chain(self, factory: LedgerFactory, reader: LedgerReader) -> None:
        first = factory.open("run-1")
        head = [first.append(ledger_entry(step=step)) for step in (1, 2)][-1]
        again = factory.open("run-1")
        third = again.append(ledger_entry(step=3))
        assert again.location == first.location
        assert third.prev_hash == head.entry_hash
        assert reader.verify(again.location).entries == 3
        assert reader.verify(again.location).valid

    def test_runs_are_independent(self, factory: LedgerFactory, reader: LedgerReader) -> None:
        one = factory.open("run-1")
        two = factory.open("run-2")
        one.append(ledger_entry("run-1"))
        stored = two.append(ledger_entry("run-2"))
        assert one.location != two.location
        assert stored.prev_hash == GENESIS_HASH
        assert [e.run_id for e in reader.entries(two.location)] == ["run-2"]
