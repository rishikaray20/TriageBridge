"""`DoctorProbe`s for `tb env doctor` (ADR 0024): memory, WSL cap, OpenSearch and Ollama.

Facts used (docs/notes/environment_doctor.md):
- Windows available memory: `GlobalMemoryStatusEx`, field `ullAvailPhys`; Linux:
  `MemAvailable` in `/proc/meminfo`. Both from the standard library (ctypes, file read).
- `.wslconfig` `[wsl2] memory` is a size; bare numbers are bytes, units such as `3GB` or
  `512MB` may be appended (learn.microsoft.com/windows/wsl/wsl-config).
- OpenSearch `GET /_cluster/health` returns `status` green, yellow or red.
- Ollama `GET /api/version` returns `{"version": ...}`; `GET /api/ps` lists loaded models
  with their `size` in bytes.
"""

from __future__ import annotations

import configparser
import ctypes
import re
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

import httpx

from triagebench.ports.system import CheckState, DoctorCheck

GIB = 1024**3
_UNITS = {"": 1, "B": 1, "KB": 1024, "MB": 1024**2, "GB": GIB, "TB": 1024**4}
_SIZE = re.compile(r"^\s*(?P<number>\d+(?:\.\d+)?)\s*(?P<unit>[KMGT]?B)?\s*$", re.IGNORECASE)
_HTTP_TIMEOUT_SECONDS = 5.0


def parse_size(text: str) -> int | None:
    """Bytes in a `.wslconfig` size (`3GB`, `512MB`, `1073741824`), or None if malformed."""
    match = _SIZE.match(text)
    if match is None:
        return None
    unit = (match["unit"] or "").upper()
    return int(float(match["number"]) * _UNITS[unit])


def _gib(size: float) -> str:
    return f"{size / GIB:.1f} GB"


def available_memory_bytes() -> int | None:
    """Physical memory available to new processes, or None if it cannot be read."""
    if sys.platform == "win32":
        return _windows_available()
    return _linux_available(Path("/proc/meminfo"))


class _MemoryStatus(ctypes.Structure):
    _fields_ = (
        ("dwLength", ctypes.c_ulong),
        ("dwMemoryLoad", ctypes.c_ulong),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    )


def _windows_available() -> int | None:  # pragma: no cover - Windows only, checked by hand
    status = _MemoryStatus()
    status.dwLength = ctypes.sizeof(_MemoryStatus)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):  # type: ignore[attr-defined,unused-ignore]
        return None
    return int(status.ullAvailPhys)


def _linux_available(meminfo: Path) -> int | None:
    try:
        lines = meminfo.read_text(encoding="ascii").splitlines()
    except OSError:
        return None
    for line in lines:
        if line.startswith("MemAvailable:"):
            return int(line.split()[1]) * 1024
    return None


@dataclass(frozen=True, slots=True)
class MemoryProbe:
    """Fails when available memory plus memory already held by Ollama is below a floor.

    Memory of a model that is already loaded counts as available: the next run reuses it.
    """

    min_bytes: int
    read_available: Callable[[], int | None]
    loaded_model_bytes: Callable[[], int]

    def check(self) -> DoctorCheck:
        """Compare available (+ loaded model) memory with the floor."""
        available = self.read_available()
        if available is None:
            return DoctorCheck("memory", CheckState.WARN, "available memory unknown")
        usable = available + self.loaded_model_bytes()
        detail = f"{_gib(usable)} usable ({_gib(available)} free), need {_gib(self.min_bytes)}"
        if usable >= self.min_bytes:
            return DoctorCheck("memory", CheckState.PASS, detail)
        hint = (
            "close memory-heavy apps (browsers, chat and game clients), keep only one "
            "model loaded, and keep the WSL cap (docs/ENVIRONMENT.md)"
        )
        return DoctorCheck("memory", CheckState.FAIL, detail, hint)


@dataclass(frozen=True, slots=True)
class WslMemoryCapProbe:
    """Checks that `.wslconfig` caps the WSL2 VM (Windows hosts only)."""

    config_path: Path
    max_bytes: int
    is_windows: bool = sys.platform == "win32"

    def check(self) -> DoctorCheck:
        """Read `[wsl2] memory` and compare it with the allowed maximum."""
        if not self.is_windows:
            return DoctorCheck("wsl-cap", CheckState.PASS, "not a Windows host")
        cap = self._configured_cap()
        hint = (
            f"set [wsl2] memory=3GB in {self.config_path}, then `wsl --shutdown` and "
            "restart Docker Desktop (docs/ENVIRONMENT.md)"
        )
        if cap is None:
            return DoctorCheck("wsl-cap", CheckState.FAIL, "no [wsl2] memory cap", hint)
        detail = f"WSL2 VM capped at {_gib(cap)} (max {_gib(self.max_bytes)})"
        state = CheckState.PASS if cap <= self.max_bytes else CheckState.FAIL
        return DoctorCheck("wsl-cap", state, detail, "" if state is CheckState.PASS else hint)

    def _configured_cap(self) -> int | None:
        parser = configparser.ConfigParser(interpolation=None)
        try:
            parser.read(self.config_path, encoding="utf-8")
        except (configparser.Error, UnicodeDecodeError):
            return None
        value = parser.get("wsl2", "memory", fallback=None)
        return parse_size(value) if value else None


def _get_json(client: httpx.Client, path: str) -> Mapping[str, object] | None:
    try:
        response = client.get(path, timeout=_HTTP_TIMEOUT_SECONDS)
        response.raise_for_status()
        body = response.json()
    except (httpx.HTTPError, ValueError):
        return None
    return body if isinstance(body, Mapping) else None


@dataclass(frozen=True, slots=True)
class OpenSearchHealthProbe:
    """Passes on cluster status green or yellow."""

    client: httpx.Client

    def check(self) -> DoctorCheck:
        """Read `/_cluster/health`."""
        body = _get_json(self.client, "/_cluster/health")
        hint = "start the lab: `docker compose up -d opensearch` (or `tb lab up`)"
        if body is None:
            return DoctorCheck("opensearch", CheckState.FAIL, "unreachable", hint)
        status = str(body.get("status", "unknown"))
        state = CheckState.PASS if status in {"green", "yellow"} else CheckState.FAIL
        return DoctorCheck(
            "opensearch",
            state,
            f"cluster status {status}",
            "" if state is CheckState.PASS else hint,
        )


@dataclass(frozen=True, slots=True)
class OllamaStatus:
    """Reads Ollama's version and loaded models over one pooled client."""

    client: httpx.Client

    def version(self) -> str | None:
        """Server version, or None if Ollama is unreachable."""
        body = _get_json(self.client, "/api/version")
        return None if body is None else str(body.get("version", ""))

    def loaded(self) -> dict[str, int]:
        """Loaded model name -> bytes in memory (empty if unreachable)."""
        body = _get_json(self.client, "/api/ps")
        models = body.get("models", []) if body is not None else []
        if not isinstance(models, list):
            return {}
        return {
            str(model.get("name", "?")): int(model.get("size", 0))
            for model in models
            if isinstance(model, Mapping)
        }

    def loaded_bytes(self) -> int:
        """Total bytes of loaded models."""
        return sum(self.loaded().values())


@dataclass(frozen=True, slots=True)
class OllamaProbe:
    """Fails if Ollama is unreachable; warns if more than one model is loaded."""

    status: OllamaStatus

    def check(self) -> DoctorCheck:
        """Report version and loaded models."""
        version = self.status.version()
        if version is None:
            hint = "start Ollama (Start menu) and check llm.ollama_url"
            return DoctorCheck("ollama", CheckState.FAIL, "unreachable", hint)
        loaded = self.status.loaded()
        names = ", ".join(f"{name} ({_gib(size)})" for name, size in loaded.items()) or "none"
        detail = f"version {version}; loaded: {names}"
        if len(loaded) > 1:
            hint = "unload extra models (`ollama stop <model>`); set OLLAMA_MAX_LOADED_MODELS=1"
            return DoctorCheck("ollama", CheckState.WARN, detail, hint)
        return DoctorCheck("ollama", CheckState.PASS, detail)
