"""Read AIT-ADS alert files (one JSON object per line) into `Alert` entities.

Formats are documented with examples in `docs/notes/dataset_formats.md`.
"""

from __future__ import annotations

import json
from collections.abc import Iterator, Mapping
from datetime import datetime
from pathlib import Path
from typing import cast

from triagebench.adapters.datasets.ait.config import AitConfig
from triagebench.adapters.datasets.ait.layout import AitLayout
from triagebench.domain.alert import Alert, SourceSystem
from triagebench.domain.entities import Host, IpAddress
from triagebench.domain.errors import IntegrityError, NotFoundError
from triagebench.domain.ids import aminer_alert_id
from triagebench.domain.provenance import Provenance
from triagebench.domain.scenario import Scenario
from triagebench.domain.time import from_epoch

_SURICATA_PREFIX = "Suricata: "

type JsonObject = Mapping[str, object]


def _read_json_lines(path: Path) -> Iterator[tuple[int, JsonObject]]:
    if not path.exists():
        msg = f"alert file missing: {path}; run `tb data download` first"
        raise NotFoundError(msg)
    with path.open(encoding="utf-8") as handle:
        for number, line in enumerate(handle, start=1):
            if line.strip():
                yield number, cast("JsonObject", json.loads(line))


def _obj(value: object, where: str) -> JsonObject:
    if not isinstance(value, Mapping):
        msg = f"expected a JSON object at {where}"
        raise IntegrityError(msg)
    return cast("JsonObject", value)


def resolve_host(scenario: Scenario, address: str) -> Host:
    """Map a detector-reported IP to the inventory host, or an `unresolved-<ip>` host."""
    host = scenario.host_by_ip(address)
    if host is not None:
        return host
    return Host(f"unresolved-{address}", IpAddress(address))


class AitWazuhAlertSource:
    """`AlertSource` for `<scenario>_wazuh.json` (Wazuh rule alerts and Suricata alerts)."""

    def __init__(self, config: AitConfig, layout: AitLayout) -> None:
        """Wire the dataset configuration and on-disk layout."""
        self._config = config
        self._layout = layout

    def iter_alerts(self, scenario: Scenario) -> Iterator[Alert]:
        """Yield alerts in file order."""
        path = self._layout.wazuh_alerts(scenario.name)
        for number, record in _read_json_lines(path):
            yield self._to_alert(scenario, path.name, number, record)

    def _to_alert(
        self, scenario: Scenario, file_name: str, number: int, record: JsonObject
    ) -> Alert:
        rule = _obj(record.get("rule"), f"{file_name}:{number} rule")
        agent = _obj(record.get("agent"), f"{file_name}:{number} agent")
        description = str(rule["description"])
        level = rule.get("level")
        groups = rule.get("groups", [])
        return Alert(
            id=str(record["id"]),
            timestamp=datetime.fromisoformat(str(record["@timestamp"])),
            rule_id=str(rule["id"]),
            rule_description=description,
            rule_groups=tuple(str(group) for group in cast("list[object]", groups)),
            severity_level=int(cast("int", level)) if level is not None else None,
            host=resolve_host(scenario, str(agent["ip"])),
            scenario_id=scenario.name,
            source_system=(
                SourceSystem.SURICATA
                if description.startswith(_SURICATA_PREFIX)
                else SourceSystem.WAZUH
            ),
            provenance=self._provenance(file_name, number),
            raw=record,
        )

    def _provenance(self, file_name: str, number: int) -> Provenance:
        info = self._config.alert_dataset
        return Provenance(info.name, info.version, file_name, number)


class AitAminerAlertSource:
    """`AlertSource` for `<scenario>_aminer.json`. Ids are synthesised (ADR 0005)."""

    def __init__(self, config: AitConfig, layout: AitLayout) -> None:
        """Wire the dataset configuration and on-disk layout."""
        self._config = config
        self._layout = layout

    def iter_alerts(self, scenario: Scenario) -> Iterator[Alert]:
        """Yield alerts in file order."""
        path = self._layout.aminer_alerts(scenario.name)
        info = self._config.alert_dataset
        for number, record in _read_json_lines(path):
            component = _obj(record.get("AnalysisComponent"), f"{path.name}:{number}")
            log_data = _obj(record.get("LogData"), f"{path.name}:{number}")
            detector = _obj(record.get("AMiner"), f"{path.name}:{number}")
            detected = cast("list[float]", log_data["DetectionTimestamp"])
            yield Alert(
                id=aminer_alert_id(scenario.name, number),
                timestamp=from_epoch(float(detected[-1])),
                rule_id=f"aminer-{component['AnalysisComponentIdentifier']}",
                rule_description=str(component["AnalysisComponentName"]),
                rule_groups=(str(component["AnalysisComponentType"]),),
                severity_level=None,
                host=resolve_host(scenario, str(detector["ID"])),
                scenario_id=scenario.name,
                source_system=SourceSystem.AMINER,
                provenance=Provenance(info.name, info.version, path.name, number),
                raw=record,
            )
