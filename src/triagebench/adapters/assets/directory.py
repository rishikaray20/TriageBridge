"""YAML-backed `AssetDirectory`: documented roles of scenario hosts, offline only.

Roles come from `config/assets.yaml` (matched on the inventory key, which is the SIEM's
`host.name`); names and addresses come from the scenario catalogue, which already drops
attacker hosts (ADR 0009). A host that no rule documents is reported as undocumented
(`None`), so a role can never reveal ground truth.
"""

from __future__ import annotations

import ipaddress
from collections.abc import Callable, Iterable
from fnmatch import fnmatchcase
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from triagebench.domain.entities import Host
from triagebench.domain.errors import ConfigurationError
from triagebench.ports.tools import AssetInfo

type HostsOf = Callable[[str], Iterable[Host]]


class AssetRule(BaseModel):
    """One role rule: a shell-style pattern on the inventory key, the role and the zone."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    match: str = Field(min_length=1)
    role: str = Field(min_length=1)
    zone: str = ""


class AssetConfig(BaseModel):
    """The whole `config/assets.yaml` file."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    version: int = Field(ge=1)
    rules: tuple[AssetRule, ...]


def load_asset_config(path: Path) -> AssetConfig:
    """Read and validate the asset configuration.

    Raises:
        ConfigurationError: If the file is missing or malformed.
    """
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        return AssetConfig.model_validate(raw)
    except (OSError, yaml.YAMLError, ValidationError) as exc:
        msg = f"invalid asset configuration {path}: {exc}"
        raise ConfigurationError(msg) from exc


class YamlAssetDirectory:
    """`AssetDirectory` combining configured roles with the catalogue's hosts."""

    def __init__(self, config: AssetConfig, hosts_of: HostsOf) -> None:
        """Wire the role rules and a function returning a scenario's documented hosts."""
        self._rules = config.rules
        self._hosts_of = hosts_of
        self._cache: dict[str, tuple[Host, ...]] = {}

    @classmethod
    def from_file(cls, path: Path, hosts_of: HostsOf) -> YamlAssetDirectory:
        """Build from `config/assets.yaml`."""
        return cls(load_asset_config(path), hosts_of)

    def lookup(self, scenario_id: str, host_or_ip: str) -> AssetInfo | None:
        """Return the documented asset with this host name or IP, else None."""
        host = self._find(scenario_id, host_or_ip.strip())
        if host is None:
            return None
        rule = next((r for r in self._rules if fnmatchcase(host.name, r.match)), None)
        if rule is None:
            return None
        ip = host.ip.value if host.ip is not None else None
        return AssetInfo(name=host.name, role=rule.role, zone=rule.zone, ip=ip)

    def _find(self, scenario_id: str, key: str) -> Host | None:
        hosts = self._hosts(scenario_id)
        address = _canonical_ip(key)
        for host in hosts:
            if address is not None and host.ip is not None and host.ip.value == address:
                return host
            if host.name == key:
                return host
        return None

    def _hosts(self, scenario_id: str) -> tuple[Host, ...]:
        if scenario_id not in self._cache:
            self._cache[scenario_id] = tuple(self._hosts_of(scenario_id))
        return self._cache[scenario_id]


def _canonical_ip(text: str) -> str | None:
    try:
        return str(ipaddress.ip_address(text))
    except ValueError:
        return None
