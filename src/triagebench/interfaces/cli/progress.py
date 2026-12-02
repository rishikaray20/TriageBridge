"""Human-readable progress on stderr, throttled so long runs stay readable."""

from __future__ import annotations

import time

import typer

_MEGABYTE = 1_000_000


class ConsoleProgress:
    """`ProgressSink` that prints at most one update per task every `interval` seconds."""

    def __init__(self, interval_seconds: float = 2.0) -> None:
        """Set the minimum time between two updates of the same task."""
        self._interval = interval_seconds
        self._last: dict[str, float] = {}

    def update(self, task: str, done: int, total: int | None = None) -> None:
        """Print `task: done/total` unless the last update for `task` was too recent."""
        now = time.monotonic()
        finished = total is not None and done >= total
        if not finished and now - self._last.get(task, 0.0) < self._interval:
            return
        self._last[task] = now
        typer.echo(f"  {task}: {_format(done, total)}", err=True)


def _format(done: int, total: int | None) -> str:
    if total is None:
        return f"{done:,}"
    if total >= _MEGABYTE:
        return f"{done / _MEGABYTE:,.1f} / {total / _MEGABYTE:,.1f} MB ({done / total:.0%})"
    return f"{done:,} / {total:,}"
