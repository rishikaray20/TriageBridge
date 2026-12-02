"""Ground truth must never reach the SIEM (ADR 0009).

Scans the generated mappings, documents written by the adapters and, when present, the lab's
real `telemetry-*` / `alerts-*` indices for label-like field names.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping
from typing import Any

import pytest

from tests.builders import alert, event, scenario
from triagebench.adapters.opensearch.alerts import OpenSearchAlertStore
from triagebench.adapters.opensearch.gateway import OpenSearchGateway
from triagebench.adapters.opensearch.mappings import IndexNames
from triagebench.adapters.opensearch.telemetry import OpenSearchTelemetryWriter

pytestmark = pytest.mark.integration

LABEL_LIKE = re.compile(r"label|attack|malicious|ground_?truth|is_attack|verdict|phase", re.I)
# Detector output, not ground truth: Emerging Threats signature metadata ("Web_Server", ...)
# that Suricata attaches to its own alerts at detection time. See docs/labelling.md.
ALLOWED = frozenset({"raw.data.alert.metadata.attack_target"})


def mapping_paths(properties: Mapping[str, Any], prefix: str = "") -> Iterator[str]:
    for name, spec in properties.items():
        path = f"{prefix}{name}"
        yield path
        yield from mapping_paths(spec.get("properties", {}), f"{path}.")


def key_paths(document: object, prefix: str = "") -> Iterator[str]:
    if isinstance(document, Mapping):
        for key, value in document.items():
            yield f"{prefix}{key}"
            yield from key_paths(value, f"{prefix}{key}.")
    elif isinstance(document, list):
        for value in document:
            yield from key_paths(value, prefix)


def leaks(paths: Iterator[str]) -> set[str]:
    return {path for path in paths if LABEL_LIKE.search(path) and path not in ALLOWED}


def scan_index(gateway: OpenSearchGateway, index: str, sample: int = 2000) -> set[str]:
    found: set[str] = set()
    for mapping in gateway.get_mapping(index).values():
        found |= leaks(mapping_paths(mapping["mappings"].get("properties", {})))
    hits = gateway.search(
        index,
        {
            "size": sample,
            "query": {"function_score": {"random_score": {"seed": 7, "field": "_seq_no"}}},
        },
    )
    for hit in hits["hits"]["hits"]:
        found |= leaks(key_paths(hit["_source"]))
    return found


def test_written_indices_carry_no_labels(gateway: OpenSearchGateway, names: IndexNames) -> None:
    lab = scenario()
    writer = OpenSearchTelemetryWriter(gateway, names)
    writer.prepare(lab)
    writer.write_events(lab, [event()])
    writer.finalize(lab)
    OpenSearchAlertStore(gateway, names).write_alerts(lab, [alert()])
    assert scan_index(gateway, names.telemetry("lab")) == set()
    assert scan_index(gateway, names.alerts("lab")) == set()


def test_lab_indices_carry_no_labels(gateway: OpenSearchGateway) -> None:
    real = IndexNames()
    indices = [
        name
        for pattern in (real.telemetry_pattern, real.alerts_pattern)
        for name in gateway.get_mapping(pattern)
        if not name.startswith("it-")
    ]
    if not indices:
        pytest.skip("no lab indices loaded")
    for index in indices:
        assert scan_index(gateway, index) == set(), index
