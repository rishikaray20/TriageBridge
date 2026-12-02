"""Deterministic identifiers, so that re-running ingestion overwrites instead of duplicating."""

from __future__ import annotations

import hashlib


def telemetry_event_id(scenario_id: str, relative_path: str, line_number: int) -> str:
    """Return a stable id for one log line: 32 hex chars of SHA-256 over its coordinates."""
    key = f"{scenario_id}\x1f{relative_path}\x1f{line_number}"
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:32]


def aminer_alert_id(scenario_id: str, line_number: int) -> str:
    """Return the id of an AMiner alert, which has none in the dataset (ADR 0005)."""
    return f"aminer-{scenario_id}-{line_number}"
