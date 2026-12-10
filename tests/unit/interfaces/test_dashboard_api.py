"""The read-only dashboard API: routes, validation and security posture (ADR 0027)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from triagebench.interfaces.api.app import SECURITY_HEADERS, create_app

pytestmark = pytest.mark.unit

EXP = "0123456789abcdef"
HOSTILE = "<img src=x onerror=alert(1)>"
DOCUMENT = {
    "schema_version": 1,
    "experiment": {
        "id": EXP,
        "name": "exp_one",
        "decisions": 2,
        "label_method": "m-v1",
        "resamples": 200,
        "seed": 7,
        "reference": None,
    },
    "tables": {
        "summary": {
            "name": "summary",
            "caption": "c",
            "columns": ["Configuration", "FNR"],
            "rows": [["react", "0.50 [0.10, 0.90]"]],
            "numeric": [False, True],
        },
        "comparisons": None,
        "latency": None,
    },
    "figures": [{"name": "tradeoff", "kind": "scatter", "title": "t", "note": ""}],
    "alerts": [
        {
            "alert_id": "a-1",
            "scenario": "lab",
            "attack": True,
            "decisions": [
                {
                    "config_id": "cfg-r",
                    "config": "react",
                    "model": "m",
                    "decision": "dismiss",
                    "forced": False,
                    "forced_cause": None,
                    "seconds": 12.5,
                    "tool_calls": 1,
                    "outcome": "FN",
                    "steps": [
                        {
                            "step": 1,
                            "kind": "tool_call",
                            "tool": "search_events",
                            "status": "hit",
                            "summary": HOSTILE,
                            "decision": "",
                        }
                    ],
                }
            ],
        }
    ],
}


@pytest.fixture
def results(tmp_path: Path) -> Path:
    report = tmp_path / "results" / EXP / "report"
    (report / "figures").mkdir(parents=True)
    (report / "dashboard.json").write_text(json.dumps(DOCUMENT), encoding="utf-8")
    (report / "figures" / "tradeoff.png").write_bytes(b"\x89PNG fake")
    (tmp_path / "results" / "not-an-id").mkdir()
    return tmp_path / "results"


@pytest.fixture
def client(results: Path) -> TestClient:
    return TestClient(create_app(results), base_url="http://127.0.0.1")


def test_health_and_listing(client: TestClient) -> None:
    assert client.get("/api/health").json() == {"status": "ok", "experiments": 1}
    (only,) = client.get("/api/experiments").json()
    assert only["id"] == EXP
    assert only["name"] == "exp_one"


def test_detail_has_tables_and_figures_but_no_alerts(client: TestClient) -> None:
    body = client.get(f"/api/experiments/{EXP}").json()
    assert body["tables"]["summary"]["rows"] == [["react", "0.50 [0.10, 0.90]"]]
    assert body["tables"]["comparisons"] is None
    assert [f["name"] for f in body["figures"]] == ["tradeoff"]
    assert "alerts" not in body


def test_alert_list_and_detail(client: TestClient) -> None:
    (summary,) = client.get(f"/api/experiments/{EXP}/alerts").json()
    assert summary == {
        "alert_id": "a-1",
        "scenario": "lab",
        "attack": True,
        "outcomes": {"react (m)": "FN"},
    }
    alert = client.get(f"/api/experiments/{EXP}/alerts/a-1").json()
    # Untrusted ledger text is returned as data (JSON), never interpreted by the server.
    assert alert["decisions"][0]["steps"][0]["summary"] == HOSTILE
    assert client.get(f"/api/experiments/{EXP}/alerts/nope").status_code == 404


@pytest.mark.parametrize(
    "path",
    [
        "/api/experiments/ffffffffffffffff",
        "/api/experiments/0123456789abcdef/figures/latency.png",
    ],
)
def test_unknown_resources_are_404(client: TestClient, path: str) -> None:
    assert client.get(path).status_code == 404


@pytest.mark.parametrize(
    "path",
    [
        "/api/experiments/not-an-id",
        "/api/experiments/..%2F..%2Fetc",
        f"/api/experiments/{EXP}/figures/..%2Fdashboard.png",
        f"/api/experiments/{EXP}/figures/Trade-Off.png",
    ],
)
def test_invalid_identifiers_are_rejected(client: TestClient, path: str) -> None:
    assert client.get(path).status_code in {404, 422}


def test_listed_figure_is_served(client: TestClient) -> None:
    response = client.get(f"/api/experiments/{EXP}/figures/tradeoff.png")
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"


def test_security_headers_on_every_response(client: TestClient) -> None:
    for path in ("/api/health", "/api/experiments/ffffffffffffffff"):
        response = client.get(path)
        for name, value in SECURITY_HEADERS.items():
            assert response.headers[name] == value
    assert "server" not in client.get("/api/health").headers


def test_read_only(client: TestClient) -> None:
    assert client.post("/api/experiments").status_code == 405
    assert client.delete(f"/api/experiments/{EXP}").status_code == 405


def test_foreign_host_is_refused(results: Path) -> None:
    rebinding = TestClient(create_app(results), base_url="http://evil.example")
    assert rebinding.get("/api/health").status_code == 400


def test_cors_only_for_the_dev_server(client: TestClient) -> None:
    dev = client.get("/api/health", headers={"Origin": "http://127.0.0.1:5173"})
    assert dev.headers["access-control-allow-origin"] == "http://127.0.0.1:5173"
    other = client.get("/api/health", headers={"Origin": "http://evil.example"})
    assert "access-control-allow-origin" not in other.headers


def test_no_swagger_ui_and_openapi_lists_only_gets(client: TestClient) -> None:
    assert client.get("/docs").status_code == 404
    spec = client.get("/api/openapi.json").json()
    methods = {m for item in spec["paths"].values() for m in item}
    assert methods == {"get"}


def test_static_app_and_client_routes(results: Path, tmp_path: Path) -> None:
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html><div id=root></div>", encoding="utf-8")
    (dist / "assets" / "app.js").write_text("console.log(1)", encoding="utf-8")
    client = TestClient(create_app(results, dist), base_url="http://127.0.0.1")
    assert "id=root" in client.get("/compare").text
    assert client.head("/alerts").status_code == 200
    assert client.get("/assets/app.js").text == "console.log(1)"
    assert client.get("/api/health").json()["status"] == "ok"


def test_missing_results_directory(tmp_path: Path) -> None:
    client = TestClient(create_app(tmp_path / "none"), base_url="http://127.0.0.1")
    assert client.get("/api/experiments").json() == []
