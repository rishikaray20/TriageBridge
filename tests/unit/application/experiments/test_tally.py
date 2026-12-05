"""TallyingLedger: forwards entries and counts tool calls, errors, repairs and gate blocks."""

from __future__ import annotations

import threading
from dataclasses import replace

import pytest

from tests.builders import T0
from tests.fakes_ledger import InMemoryLedger
from triagebench.application.experiments.tally import LedgerTally, TallyingLedger
from triagebench.domain.ledger import EntryKind, LedgerEntry

pytestmark = pytest.mark.unit

BASE = LedgerEntry("r", "a-1", "react", "m1", "t@v1", 1, EntryKind.TOOL_CALL, T0, status="hit")


def test_counts_per_alert_and_forwards_to_the_inner_ledger() -> None:
    inner = InMemoryLedger("memory://x")
    ledger = TallyingLedger(inner)
    entries = [
        replace(BASE, kind=EntryKind.RUN_START, alert_id=""),
        BASE,
        replace(BASE, status="error"),
        replace(BASE, status="skipped", data={"coercions": ["host"]}),
        replace(BASE, data={"coercions": ["host", "sources"]}),
        replace(BASE, kind=EntryKind.GATE, data={"passed": True}),
        replace(BASE, kind=EntryKind.MODEL_TURN),
        replace(BASE, alert_id="a-2", kind=EntryKind.GATE, data={"passed": False}),
    ]
    stored = [ledger.append(entry) for entry in entries]
    assert inner.entries == stored
    assert ledger.location == "memory://x"
    assert ledger.take("a-1") == LedgerTally(tool_calls=3, tool_errors=1, argument_repairs=1)
    assert ledger.take("a-2") == LedgerTally(gate_triggered=True)
    assert ledger.take("a-1") == LedgerTally()


def test_appends_from_many_threads_keep_one_valid_chain() -> None:
    inner = InMemoryLedger()
    ledger = TallyingLedger(inner)

    def write(alert_id: str) -> None:
        for _ in range(50):
            ledger.append(replace(BASE, alert_id=alert_id))

    threads = [threading.Thread(target=write, args=(f"a-{i}",)) for i in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert all(ledger.take(f"a-{i}").tool_calls == 50 for i in range(4))
    hashes = [entry.prev_hash for entry in inner.entries[1:]]
    assert hashes == [entry.entry_hash for entry in inner.entries[:-1]]
