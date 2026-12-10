"""Latency profile (final build, Step 5): where does an investigation spend its time?

Reads every run ledger under `data/runs/` (no labels, no model, no SIEM) and prints a
Markdown report:

- model turns that reached the model server (cache misses), per model and run date:
  count, mean, p50 and p95 seconds, and seconds per 1,000 prompt tokens;
- tool calls per tool: the time between the previous ledger entry and the TOOL_CALL entry,
  which is written right after the tool returns (an upper bound on the tool's own time);
- the share of investigation wall time spent in uncached model turns.

Usage: uv run python scripts/latency_profile.py [runs_dir]
"""

from __future__ import annotations

import itertools
import json
import statistics
import sys
from collections import defaultdict
from collections.abc import Iterable, Sequence
from datetime import datetime
from pathlib import Path

Entry = dict[str, object]
PERCENTILE_95 = 0.95


def _load(runs_dir: Path) -> list[list[Entry]]:
    ledgers: list[list[Entry]] = []
    for path in sorted(runs_dir.glob("*.jsonl")):
        with path.open(encoding="utf-8") as handle:
            ledgers.append([json.loads(line) for line in handle if line.strip()])
    return ledgers


def _time(entry: Entry) -> datetime:
    return datetime.fromisoformat(str(entry["timestamp"]))


def _number(entry: Entry, key: str) -> float:
    value = entry[key]
    return float(value) if isinstance(value, int | float) else 0.0


def _cached(entry: Entry) -> bool:
    data = entry["data"]
    return isinstance(data, dict) and bool(data.get("cached"))


def _p95(values: Sequence[float]) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(PERCENTILE_95 * len(ordered)))]


def _row(label: str, values: Sequence[float], extra: str = "") -> str:
    mean = statistics.fmean(values)
    median = statistics.median(values)
    return f"| {label} | {len(values)} | {mean:.1f} | {median:.1f} | {_p95(values):.1f} |{extra}"


def model_rows(ledgers: Iterable[list[Entry]]) -> list[str]:
    """One row per (model, run date) over uncached model turns."""
    seconds: dict[tuple[str, str], list[float]] = defaultdict(list)
    per_k: dict[tuple[str, str], list[float]] = defaultdict(list)
    for entries in ledgers:
        for entry in entries:
            if entry["kind"] != "model_turn" or _cached(entry):
                continue
            key = (str(entry["model"]), str(entry["timestamp"])[:10])
            latency = _number(entry, "latency_seconds")
            seconds[key].append(latency)
            tokens = _number(entry, "prompt_tokens")
            if tokens > 0:
                per_k[key].append(latency / tokens * 1000)
    rows = []
    for key in sorted(seconds):
        rate = statistics.median(per_k[key]) if per_k[key] else 0.0
        rows.append(_row(f"{key[0]}, {key[1]}", seconds[key], f" {rate:.1f} |"))
    return rows


def tool_rows(ledgers: Iterable[list[Entry]]) -> list[str]:
    """One row per tool: gap between the previous entry and the TOOL_CALL entry."""
    gaps: dict[str, list[float]] = defaultdict(list)
    for entries in ledgers:
        for previous, entry in itertools.pairwise(entries):
            if entry["kind"] == "tool_call" and entry["status"] != "skipped":
                gap = (_time(entry) - _time(previous)).total_seconds()
                gaps[str(entry["tool"])].append(max(gap, 0.0))
    return [_row(tool, gaps[tool]) for tool in sorted(gaps)]


def wall_breakdown(ledgers: Iterable[list[Entry]]) -> dict[str, float]:
    """Wall seconds within one alert's investigation, by what the next entry records."""
    totals: dict[str, float] = defaultdict(float)
    for entries in ledgers:
        for previous, entry in itertools.pairwise(entries):
            same = previous["alert_id"] == entry["alert_id"] and entry["alert_id"]
            if not same or previous["strategy"] != entry["strategy"]:
                continue
            gap = max((_time(entry) - _time(previous)).total_seconds(), 0.0)
            kind = str(entry["kind"])
            if kind == "model_turn":
                kind = "model turn (error)" if entry["status"] == "error" else "model turn"
            totals[kind] += gap
    return totals


def main(argv: Sequence[str]) -> None:
    """Print the Markdown profile."""
    runs_dir = Path(argv[1]) if len(argv) > 1 else Path("data/runs")
    ledgers = _load(runs_dir)
    print(f"Ledgers: {len(ledgers)} in `{runs_dir.as_posix()}`\n")
    print("## Uncached model turns\n")
    print("| model, run date (UTC) | turns | mean s | p50 s | p95 s | p50 s per 1k prompt tokens |")
    print("|---|---:|---:|---:|---:|---:|")
    print("\n".join(model_rows(ledgers)))
    print("\n## Tool calls (upper bound: gap before the TOOL_CALL entry)\n")
    print("| tool | calls | mean s | p50 s | p95 s |")
    print("|---|---:|---:|---:|---:|")
    print("\n".join(tool_rows(ledgers)))
    totals = wall_breakdown(ledgers)
    wall = sum(totals.values())
    print("\n## Wall time inside investigations\n")
    print("| spent before | seconds | share |")
    print("|---|---:|---:|")
    for kind, seconds in sorted(totals.items(), key=lambda item: -item[1]):
        print(f"| {kind} | {seconds:,.0f} | {seconds / wall:.1%} |")


if __name__ == "__main__":
    main(sys.argv)
