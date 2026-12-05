"""A `LedgerWriter` decorator that counts tool calls and gate blocks per alert.

The runner wraps each config's ledger in a `TallyingLedger`, so the statistics of a
`DecisionRecord` come from the entries as they are written, not from re-reading files.
Appends are serialised with a lock because a worker pool shares one ledger per config.

Counting rules: every TOOL_CALL entry except `skipped` ones (not executed) is a tool call;
`error` status is a tool error; a call whose `data.coercions` is non-empty counts as one
argument repair; a GATE entry with `data.passed == false` sets `gate_triggered`.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, replace

from triagebench.domain.ledger import EntryKind, LedgerEntry
from triagebench.ports.ledger import LedgerWriter

SKIPPED = "skipped"
ERROR = "error"


@dataclass(frozen=True, slots=True)
class LedgerTally:
    """Counts taken from one alert's ledger entries."""

    tool_calls: int = 0
    tool_errors: int = 0
    argument_repairs: int = 0
    gate_triggered: bool = False

    def add(self, entry: LedgerEntry) -> LedgerTally:
        """This tally updated with `entry`."""
        if entry.kind is EntryKind.TOOL_CALL and entry.status != SKIPPED:
            return replace(
                self,
                tool_calls=self.tool_calls + 1,
                tool_errors=self.tool_errors + (entry.status == ERROR),
                argument_repairs=self.argument_repairs + bool(entry.data.get("coercions")),
            )
        if entry.kind is EntryKind.GATE and entry.data.get("passed") is False:
            return replace(self, gate_triggered=True)
        return self


class TallyingLedger:
    """`LedgerWriter` that forwards to `inner` and tallies entries by alert id."""

    def __init__(self, inner: LedgerWriter) -> None:
        """Wrap `inner`."""
        self._inner = inner
        self._lock = threading.Lock()
        self._tallies: dict[str, LedgerTally] = {}

    @property
    def location(self) -> str:
        """The wrapped ledger's location."""
        return self._inner.location

    def append(self, entry: LedgerEntry) -> LedgerEntry:
        """Store `entry` through the wrapped ledger, then count it."""
        with self._lock:
            stored = self._inner.append(entry)
            if entry.alert_id:
                current = self._tallies.get(entry.alert_id, LedgerTally())
                self._tallies[entry.alert_id] = current.add(stored)
        return stored

    def take(self, alert_id: str) -> LedgerTally:
        """Return and forget the tally of `alert_id` (zero if it wrote nothing)."""
        with self._lock:
            return self._tallies.pop(alert_id, LedgerTally())
