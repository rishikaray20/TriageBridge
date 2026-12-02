from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from triagebench.adapters.system.compose_lab import ComposeLabController, _parse_ps
from triagebench.adapters.system.tools import CommandToolProbe, default_probes
from triagebench.domain.errors import ExternalServiceError

pytestmark = pytest.mark.unit

MODULE = "triagebench.adapters.system.compose_lab"


def ps_line(service: str, state: str = "running", health: str = "healthy") -> str:
    return json.dumps(
        {"Service": service, "State": state, "Health": health, "Status": f"Up ({health})"}
    )


class TestParsePs:
    def test_reports_lab_services_only(self) -> None:
        output = "\n".join(
            [ps_line("opensearch"), "", ps_line("dashboards", health="starting"), ps_line("dev")]
        )
        health = _parse_ps(output)
        assert [(h.name, h.healthy) for h in health] == [
            ("opensearch", True),
            ("dashboards", False),
        ]
        assert health[1].detail == "Up (starting)"

    def test_empty(self) -> None:
        assert _parse_ps("") == []


class TestComposeController:
    def test_missing_docker(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(f"{MODULE}.shutil.which", lambda _: None)
        with pytest.raises(ExternalServiceError, match="not installed"):
            ComposeLabController(Path("docker-compose.yml")).down()

    def test_commands_and_failures(self, monkeypatch: pytest.MonkeyPatch) -> None:
        calls: list[list[str]] = []

        def fake_run(command: list[str], **_: object) -> subprocess.CompletedProcess[str]:
            calls.append(command)
            failing = "down" in command
            return subprocess.CompletedProcess(
                command, 1 if failing else 0, ps_line("opensearch"), "boom"
            )

        monkeypatch.setattr(f"{MODULE}.shutil.which", lambda _: "docker")
        monkeypatch.setattr(f"{MODULE}.subprocess.run", fake_run)
        controller = ComposeLabController(Path("docker-compose.yml"))
        controller.up(with_dashboards=False)
        assert calls[-1][-1] == "opensearch"
        controller.up(with_dashboards=True)
        assert calls[-1][-2:] == ["opensearch", "dashboards"]
        assert controller.status()[0].healthy
        with pytest.raises(ExternalServiceError, match="boom"):
            controller.down()

    def test_timeout(self, monkeypatch: pytest.MonkeyPatch) -> None:
        def slow(command: list[str], **_: object) -> subprocess.CompletedProcess[str]:
            raise subprocess.TimeoutExpired(command, 1)

        monkeypatch.setattr(f"{MODULE}.shutil.which", lambda _: "docker")
        monkeypatch.setattr(f"{MODULE}.subprocess.run", slow)
        with pytest.raises(ExternalServiceError, match="failed"):
            ComposeLabController(Path("x.yml")).status()


class TestToolProbe:
    def test_found_with_version(self) -> None:
        probe = CommandToolProbe(
            "python", (sys.executable, "-c", "print('Python 3.12.10')"), "hint"
        )
        status = probe.probe()
        assert (status.found, status.version) == (True, "3.12.10")

    def test_not_found(self) -> None:
        status = CommandToolProbe("nope", ("definitely-not-a-tool-xyz",), "install it").probe()
        assert (status.found, status.hint) == (False, "install it")

    def test_failing_or_versionless_command(self) -> None:
        failing = CommandToolProbe("x", (sys.executable, "-c", "raise SystemExit(3)"), "h").probe()
        silent = CommandToolProbe("x", (sys.executable, "-c", "print('no version')"), "h").probe()
        assert not failing.found
        assert not silent.found

    def test_default_probes_cover_required_tools(self) -> None:
        names = {probe.name for probe in default_probes()}
        assert {"docker", "docker compose", "git", "python", "uv", "node", "ollama"} <= names
