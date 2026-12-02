"""`ToolProbe`s that run `<tool> --version` and extract a version string."""

from __future__ import annotations

import re
import shutil
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass

from triagebench.ports.system import ToolStatus

_VERSION = re.compile(r"(\d+\.\d+(?:\.\d+)?)")
_TIMEOUT_SECONDS = 20


@dataclass(frozen=True, slots=True)
class CommandToolProbe:
    """Probes a tool by running a version command."""

    name: str
    command: Sequence[str]
    hint: str

    def probe(self) -> ToolStatus:
        """Run the version command; report not-found instead of raising."""
        executable = shutil.which(self.command[0])
        if executable is None:
            return ToolStatus(self.name, found=False, hint=self.hint)
        try:
            completed = subprocess.run(  # noqa: S603 - executable resolved by shutil.which
                [executable, *self.command[1:]],
                capture_output=True,
                text=True,
                timeout=_TIMEOUT_SECONDS,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            return ToolStatus(self.name, found=False, hint=f"{self.hint} ({exc})")
        output = f"{completed.stdout}\n{completed.stderr}"
        match = _VERSION.search(output)
        if completed.returncode != 0 or match is None:
            return ToolStatus(self.name, found=False, hint=self.hint)
        return ToolStatus(self.name, found=True, version=match.group(1))


def default_probes() -> tuple[CommandToolProbe, ...]:
    """Probes for every tool the project needs, with Windows install hints."""
    return (
        CommandToolProbe("docker", ("docker", "--version"), "winget install Docker.DockerDesktop"),
        CommandToolProbe(
            "docker compose", ("docker", "compose", "version"), "included with Docker Desktop"
        ),
        CommandToolProbe("git", ("git", "--version"), "winget install Git.Git"),
        CommandToolProbe("python", ("python", "--version"), "winget install Python.Python.3.12"),
        CommandToolProbe("uv", ("uv", "--version"), "winget install astral-sh.uv"),
        CommandToolProbe("node", ("node", "--version"), "winget install OpenJS.NodeJS.LTS"),
        CommandToolProbe("npm", ("npm", "--version"), "installed with Node.js"),
        CommandToolProbe("ollama", ("ollama", "--version"), "winget install Ollama.Ollama"),
    )
