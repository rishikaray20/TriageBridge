"""Scenario catalogue backed by the AIT config and each scenario's host inventory."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

import yaml

from triagebench.adapters.datasets.ait.config import AitConfig
from triagebench.adapters.datasets.ait.layout import AitLayout
from triagebench.domain.entities import Host, IpAddress
from triagebench.domain.errors import IntegrityError
from triagebench.domain.scenario import Scenario
from triagebench.domain.time import TimeWindow

_ATTACKER_GROUP = "attacker"


class AitScenarioCatalog:
    """`ScenarioCatalog` for AIT-LDSv2.

    Hosts come from `processing/config/servers.yaml` once the scenario is unpacked. Hosts in
    the `attacker` group, or listed in `excluded_hosts`, are dropped: their addresses must
    not reach agents (ADR 0009).
    """

    def __init__(self, config: AitConfig, layout: AitLayout) -> None:
        """Wire the dataset configuration and on-disk layout."""
        self._config = config
        self._layout = layout

    def names(self) -> tuple[str, ...]:
        """Configured scenario names, in configuration order."""
        return tuple(self._config.scenarios)

    def get(self, name: str) -> Scenario:
        """Return the scenario with its monitored hosts (none if not yet unpacked)."""
        start, end = self._config.window_bounds(name)
        inventory = self._layout.servers_inventory(name)
        hosts = self._load_hosts(inventory) if inventory.exists() else ()
        return Scenario(
            name=name,
            window=TimeWindow(start, end),
            hosts=hosts,
            description=f"{self._config.log_dataset.name} scenario {name}",
        )

    def _load_hosts(self, inventory: Path) -> tuple[Host, ...]:
        raw = yaml.safe_load(inventory.read_text(encoding="utf-8"))
        if not isinstance(raw, Mapping):
            msg = f"unexpected inventory format in {inventory}"
            raise IntegrityError(msg)
        hosts: list[Host] = []
        for key, entry in sorted(raw.items()):
            if self._is_excluded(str(key), entry):
                continue
            address = entry.get("default_ipv4_address") if isinstance(entry, Mapping) else None
            hosts.append(Host(str(key), IpAddress(str(address)) if address else None))
        return tuple(hosts)

    def _is_excluded(self, key: str, entry: object) -> bool:
        if key in self._config.excluded_hosts:
            return True
        groups = entry.get("groups", ()) if isinstance(entry, Mapping) else ()
        return _ATTACKER_GROUP in groups
