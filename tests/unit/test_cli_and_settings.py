from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from triagebench.bootstrap.settings import Settings
from triagebench.interfaces.cli.app import app

pytestmark = pytest.mark.unit

runner = CliRunner()


def test_settings_precedence(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config = tmp_path / "c.yaml"
    config.write_text("opensearch: {url: 'http://yaml:9200', index_prefix: y-}\n", encoding="utf-8")
    monkeypatch.setenv("TB_CONFIG_FILE", str(config))
    monkeypatch.setenv("TB_OPENSEARCH__URL", "http://env:9200")
    settings = Settings()
    assert settings.opensearch.url == "http://env:9200"
    assert settings.opensearch.index_prefix == "y-"


def test_repository_default_config_loads(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TB_CONFIG_FILE", raising=False)
    settings = Settings()
    assert settings.labels.methods[0] == "ait-event-v1"
    assert settings.downloads.budget_gb == 10


@pytest.mark.parametrize("group", ["env", "lab", "data", "splits"])
def test_help_lists_command_groups(group: str) -> None:
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    assert group in result.output


def test_splits_verify_fails_when_not_frozen(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TB_PATHS__SPLITS_MANIFEST", str(tmp_path / "m.json"))
    monkeypatch.setenv("TB_PATHS__SPLITS_LOCK", str(tmp_path / "lock"))
    monkeypatch.setenv("TB_LOGGING__JSON_FORMAT", "false")
    result = runner.invoke(app, ["splits", "verify"])
    assert result.exit_code == 1
    assert "not frozen" in result.output
