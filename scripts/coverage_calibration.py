"""Quiet-run calibration for coverage (ADR 0023): longest runs of empty 60-minute buckets.

Telemetry only (no labels), per dev scenario, host and source. Prints a Markdown table;
`docs/notes/coverage_calibration.md` records the result and the tolerances derived from it.

Usage: uv run python scripts/coverage_calibration.py [scenario ...]   (default: dev scenarios
with a telemetry index)
"""

from __future__ import annotations

import sys
from collections.abc import Mapping, Sequence

import httpx

from triagebench.bootstrap.settings import Settings

HOUR_SECONDS = 3600


def _runs(counts: Sequence[int]) -> list[int]:
    """Lengths of runs of zeros between the first and the last bucket."""
    runs: list[int] = []
    current = 0
    for count in counts:
        if count == 0:
            current += 1
            continue
        if current:
            runs.append(current)
        current = 0
    return runs


def _body() -> Mapping[str, object]:
    histogram = {"field": "@timestamp", "fixed_interval": f"{HOUR_SECONDS}s", "min_doc_count": 0}
    per_source = {
        "terms": {"field": "event.dataset", "size": 50},
        "aggs": {"b": {"date_histogram": histogram}},
    }
    return {
        "size": 0,
        "aggs": {"h": {"terms": {"field": "host.name", "size": 200}, "aggs": {"s": per_source}}},
    }


def calibrate(client: httpx.Client, scenario: str) -> None:
    """Print one row per (source, host): events, hours, empty hours, longest quiet run."""
    response = client.post(f"/telemetry-{scenario}/_search", json=_body())
    response.raise_for_status()
    for host in response.json()["aggregations"]["h"]["buckets"]:
        for source in host["s"]["buckets"]:
            counts = [int(b["doc_count"]) for b in source["b"]["buckets"]]
            runs = _runs(counts)
            empty = sum(1 for c in counts if c == 0)
            longest = max(runs, default=0)
            print(
                f"| {scenario} | {source['key']} | {host['key']} | {source['doc_count']} | "
                f"{len(counts)} | {empty} | {longest} |"
            )


def main(argv: Sequence[str]) -> None:
    """Calibrate the given scenarios (default: the dev scenarios with telemetry)."""
    settings = Settings()
    with httpx.Client(base_url=settings.opensearch.url, timeout=120.0) as client:
        scenarios = list(argv) or _dev_with_telemetry(client)
        print("| scenario | source | host | events | hours | empty hours | longest quiet run (h) |")
        print("|---|---|---|---:|---:|---:|---:|")
        for scenario in scenarios:
            calibrate(client, scenario)


def _dev_with_telemetry(client: httpx.Client) -> list[str]:
    dev = ("russellmitchell", "fox", "harrison", "santos")
    return [s for s in dev if client.head(f"/telemetry-{s}").status_code == httpx.codes.OK]


if __name__ == "__main__":
    main(sys.argv[1:])
