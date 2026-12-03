"""The YAML asset directory and `config/assets.yaml` (no attack vocabulary, ADR 0009)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from tests.builders import DB, WEB
from triagebench.adapters.assets.directory import (
    AssetConfig,
    AssetRule,
    YamlAssetDirectory,
    load_asset_config,
)
from triagebench.domain.entities import Host, IpAddress
from triagebench.domain.errors import ConfigurationError

pytestmark = pytest.mark.unit

REPO_CONFIG = Path(__file__).resolve().parents[3] / "config" / "assets.yaml"
ATTACK_WORDS = re.compile(
    r"attack|malicious|adversar|red[ -]?team|kali|intrud|compromis|exploit|threat|hacker|"
    r"victim|pentest|c2\b|command and control|exfiltrat",
    re.IGNORECASE,
)


def directory(*rules: AssetRule) -> YamlAssetDirectory:
    hosts = {"lab": (WEB, DB, Host("ext_user_1", IpAddress("192.168.1.9")))}
    return YamlAssetDirectory(AssetConfig(version=1, rules=rules), lambda name: hosts.get(name, ()))


class TestRepositoryConfig:
    def test_loads(self) -> None:
        config = load_asset_config(REPO_CONFIG)
        assert len(config.rules) >= 10

    def test_no_role_or_zone_mentions_the_attack(self) -> None:
        config = load_asset_config(REPO_CONFIG)
        for rule in config.rules:
            assert not ATTACK_WORDS.search(f"{rule.match} {rule.role} {rule.zone}"), rule

    def test_the_attacker_inventory_key_is_undocumented(self) -> None:
        config = load_asset_config(REPO_CONFIG)
        hosts = (Host("attacker_0", IpAddress("192.168.230.122")), Host("webserver"))
        assets = YamlAssetDirectory(config, lambda _: hosts)
        assert assets.lookup("russellmitchell", "attacker_0") is None
        assert assets.lookup("russellmitchell", "192.168.230.122") is None
        found = assets.lookup("russellmitchell", "webserver")
        assert found is not None
        assert found.zone == "dmz"

    @pytest.mark.parametrize(
        ("key", "zone"),
        [
            ("internal_employee_3", "intranet"),
            ("remote_employee_0", "internet"),
            ("ext_user_5", "internet"),
            ("mail", "dmz"),
            ("morris_mail", "internet"),
            ("inet-firewall", "perimeter"),
        ],
    )
    def test_inventory_keys_map_to_zones(self, key: str, zone: str) -> None:
        assets = YamlAssetDirectory(load_asset_config(REPO_CONFIG), lambda _: (Host(key),))
        found = assets.lookup("fox", key)
        assert found is not None
        assert found.zone == zone


class TestLookup:
    def test_by_name_and_ip_first_rule_wins(self) -> None:
        assets = directory(
            AssetRule(match="web-*", role="web server", zone="dmz"),
            AssetRule(match="*", role="other host"),
        )
        by_name = assets.lookup("lab", "web-1")
        by_ip = assets.lookup("lab", " 10.0.0.10 ")
        assert by_name == by_ip
        assert by_name is not None
        assert (by_name.role, by_name.ip) == ("web server", "10.0.0.10")
        db = assets.lookup("lab", "db-1")
        assert db is not None
        assert db.role == "other host"

    def test_unknown_or_unmatched_hosts_are_undocumented(self) -> None:
        assets = directory(AssetRule(match="web-*", role="web server"))
        assert assets.lookup("lab", "db-1") is None
        assert assets.lookup("lab", "10.9.9.9") is None
        assert assets.lookup("other", "web-1") is None

    def test_hosts_are_loaded_once_per_scenario(self) -> None:
        calls: list[str] = []

        def hosts_of(name: str) -> tuple[Host, ...]:
            calls.append(name)
            return (WEB,)

        assets = YamlAssetDirectory(AssetConfig(version=1, rules=()), hosts_of)
        assets.lookup("lab", "web-1")
        assets.lookup("lab", "web-1")
        assert calls == ["lab"]

    def test_host_without_ip(self) -> None:
        assets = YamlAssetDirectory(
            AssetConfig(version=1, rules=(AssetRule(match="*", role="server"),)),
            lambda _: (Host("bare"),),
        )
        found = assets.lookup("lab", "bare")
        assert found is not None
        assert found.ip is None


class TestLoading:
    def test_from_file(self, tmp_path: Path) -> None:
        path = tmp_path / "assets.yaml"
        path.write_text(
            "version: 1\nrules:\n  - {match: 'web-*', role: web server}\n", encoding="utf-8"
        )
        found = YamlAssetDirectory.from_file(path, lambda _: (WEB,)).lookup("lab", "web-1")
        assert found is not None
        assert found.zone == ""

    @pytest.mark.parametrize(
        "content",
        ["version: 1\nrules: [{match: x}]\n", "rules: [\n", "version: 1\nrules: []\nextra: 1\n"],
    )
    def test_invalid_files(self, tmp_path: Path, content: str) -> None:
        path = tmp_path / "assets.yaml"
        path.write_text(content, encoding="utf-8")
        with pytest.raises(ConfigurationError):
            load_asset_config(path)

    def test_missing_file(self, tmp_path: Path) -> None:
        with pytest.raises(ConfigurationError):
            load_asset_config(tmp_path / "missing.yaml")
