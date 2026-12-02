"""`LabController` that drives `docker compose` for the services in `docker-compose.yml`."""

from __future__ import annotations

import json
import shutil
import subprocess
from collections.abc import Sequence
from pathlib import Path

from triagebench.domain.errors import ExternalServiceError
from triagebench.ports.system import ServiceHealth

_LAB_SERVICES = ("opensearch", "dashboards")
_UP_TIMEOUT_SECONDS = 300


class ComposeLabController:
    """Starts, stops and inspects the lab with the Docker Compose CLI."""

    def __init__(self, compose_file: Path) -> None:
        """Use the compose file at `compose_file`."""
        self._compose_file = compose_file

    def up(self, *, with_dashboards: bool) -> None:
        """`docker compose up -d --wait` for OpenSearch (and Dashboards if requested)."""
        profile = ["--profile", "dashboards"] if with_dashboards else []
        services = list(_LAB_SERVICES) if with_dashboards else ["opensearch"]
        self._run(
            [*profile, "up", "-d", "--wait", "--wait-timeout", str(_UP_TIMEOUT_SECONDS), *services],
            timeout=_UP_TIMEOUT_SECONDS + 60,
        )

    def down(self) -> None:
        """`docker compose down` for all lab profiles; named volumes are kept."""
        self._run(["--profile", "dashboards", "down"], timeout=120)

    def status(self) -> tuple[ServiceHealth, ...]:
        """Report each running lab service's container health."""
        output = self._run(["--profile", "dashboards", "ps", "--format", "json"], timeout=60)
        return tuple(_parse_ps(output))

    def _run(self, arguments: Sequence[str], *, timeout: int) -> str:
        docker = shutil.which("docker")
        if docker is None:
            msg = "docker is not installed or not on PATH"
            raise ExternalServiceError(msg)
        command = [docker, "compose", "-f", str(self._compose_file), *arguments]
        try:
            completed = subprocess.run(  # noqa: S603 - executable resolved by shutil.which
                command, capture_output=True, text=True, timeout=timeout, check=False
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            msg = f"docker compose failed: {exc}"
            raise ExternalServiceError(msg) from exc
        if completed.returncode != 0:
            msg = f"docker compose {' '.join(arguments)} failed: {completed.stderr.strip()}"
            raise ExternalServiceError(msg)
        return completed.stdout


def _parse_ps(output: str) -> list[ServiceHealth]:
    """Parse `docker compose ps --format json` (one JSON object per line)."""
    services: list[ServiceHealth] = []
    for line in output.splitlines():
        if not line.strip():
            continue
        record = json.loads(line)
        name = str(record.get("Service", ""))
        if name not in _LAB_SERVICES:
            continue
        health = str(record.get("Health", ""))
        state = str(record.get("State", ""))
        services.append(
            ServiceHealth(
                name=name,
                healthy=state == "running" and health == "healthy",
                detail=str(record.get("Status", state)),
            )
        )
    return services
