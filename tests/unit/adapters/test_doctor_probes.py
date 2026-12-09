from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest

from triagebench.adapters.system.doctor import (
    GIB,
    MemoryProbe,
    OllamaProbe,
    OllamaStatus,
    OpenSearchHealthProbe,
    WslMemoryCapProbe,
    _linux_available,
    parse_size,
)
from triagebench.ports.system import CheckState

pytestmark = pytest.mark.unit

Routes = dict[str, object]


def client(routes: Routes, base: str = "http://svc") -> httpx.Client:
    def handle(request: httpx.Request) -> httpx.Response:
        body = routes.get(request.url.path)
        if body is None:
            return httpx.Response(404)
        if isinstance(body, Exception):
            raise body
        return httpx.Response(200, content=json.dumps(body))

    return httpx.Client(base_url=base, transport=httpx.MockTransport(handle))


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("3GB", 3 * GIB),
        ("512mb", 512 * 1024**2),
        ("1073741824", GIB),
        ("2.5GB", int(2.5 * GIB)),
        ("lots", None),
    ],
)
def test_parse_size(text: str, expected: int | None) -> None:
    assert parse_size(text) == expected


def test_linux_meminfo(tmp_path: Path) -> None:
    meminfo = tmp_path / "meminfo"
    meminfo.write_text("MemTotal: 8000 kB\nMemAvailable: 2048 kB\n", encoding="ascii")
    assert _linux_available(meminfo) == 2048 * 1024
    meminfo.write_text("MemTotal: 8000 kB\n", encoding="ascii")
    assert _linux_available(meminfo) is None
    assert _linux_available(tmp_path / "missing") is None


def memory(available: int | None, loaded: int = 0) -> MemoryProbe:
    reader: Callable[[], int | None] = lambda: available  # noqa: E731
    return MemoryProbe(3 * GIB, reader, lambda: loaded)


def test_memory_counts_loaded_models_as_usable() -> None:
    assert memory(2 * GIB, loaded=GIB).check().state is CheckState.PASS
    failed = memory(2 * GIB).check()
    assert failed.state is CheckState.FAIL
    assert "close" in failed.hint
    assert memory(None).check().state is CheckState.WARN


def wsl(tmp_path: Path, content: str | None, *, windows: bool = True) -> WslMemoryCapProbe:
    path = tmp_path / ".wslconfig"
    if content is not None:
        path.write_text(content, encoding="utf-8")
    return WslMemoryCapProbe(path, int(3.5 * GIB), is_windows=windows)


def test_wsl_cap(tmp_path: Path) -> None:
    assert wsl(tmp_path, "[wsl2]\nmemory=3GB\n").check().state is CheckState.PASS
    assert wsl(tmp_path, "[wsl2]\nmemory=6GB\n").check().state is CheckState.FAIL
    assert wsl(tmp_path, "[wsl2]\nswap=2GB\n").check().state is CheckState.FAIL
    assert wsl(tmp_path, "not an ini [").check().state is CheckState.FAIL
    assert wsl(tmp_path, None).check().state is CheckState.FAIL
    assert wsl(tmp_path, None, windows=False).check().state is CheckState.PASS


@pytest.mark.parametrize(
    ("routes", "state"),
    [
        ({"/_cluster/health": {"status": "green"}}, CheckState.PASS),
        ({"/_cluster/health": {"status": "yellow"}}, CheckState.PASS),
        ({"/_cluster/health": {"status": "red"}}, CheckState.FAIL),
        ({"/_cluster/health": httpx.ConnectError("down")}, CheckState.FAIL),
        ({}, CheckState.FAIL),
    ],
)
def test_opensearch_health(routes: Routes, state: CheckState) -> None:
    assert OpenSearchHealthProbe(client(routes)).check().state is state


def ollama(models: object) -> OllamaStatus:
    return OllamaStatus(
        client({"/api/version": {"version": "0.40.21"}, "/api/ps": {"models": models}})
    )


def test_ollama_reports_version_and_loaded_models() -> None:
    status = ollama([{"name": "llama3.2:3b", "size": GIB}])
    check = OllamaProbe(status).check()
    assert check.state is CheckState.PASS
    assert "0.40.21" in check.detail
    assert "llama3.2:3b" in check.detail
    assert status.loaded_bytes() == GIB


def test_ollama_warns_on_several_loaded_models() -> None:
    models = [{"name": "a", "size": 1}, {"name": "b", "size": 2}, "junk"]
    check = OllamaProbe(ollama(models)).check()
    assert check.state is CheckState.WARN
    assert "OLLAMA_MAX_LOADED_MODELS" in check.hint


def test_ollama_unreachable_or_odd_payloads() -> None:
    down = OllamaStatus(client({}))
    assert OllamaProbe(down).check().state is CheckState.FAIL
    assert down.loaded() == {}
    assert ollama("not a list").loaded() == {}
    listing = OllamaStatus(client({"/api/version": {"version": "1"}, "/api/ps": ["x"]}))
    assert listing.loaded() == {}
