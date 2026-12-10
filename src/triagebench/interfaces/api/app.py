"""The read-only dashboard API over `results/<id>/report/dashboard.json` (ADR 0027).

Security posture (single-user, local research tool):
- GET only, no state, no writes; the analyst override in the web app stays in the browser.
- Served on 127.0.0.1 (`tb dashboard serve`); a Host allowlist stops DNS rebinding.
- CORS only for the Vite dev server; production serves web and API from one origin.
- Strict security headers and a CSP without third-party origins; Swagger UI is off
  because it loads scripts from a CDN.
- Path parameters are validated identifiers looked up in the loaded documents; no file
  path is built from a raw request value.
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from functools import cache
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi import Path as PathParam
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from triagebench.interfaces.api.schemas import (
    Alert,
    AlertSummary,
    Document,
    Experiment,
    ExperimentDetail,
    Health,
)

EXPERIMENT_ID = r"^[0-9a-f]{16}$"
_EXPERIMENT_DIR = re.compile(EXPERIMENT_ID)
DEV_ORIGINS = ("http://127.0.0.1:5173", "http://localhost:5173")
LOCAL_HOSTS = ("127.0.0.1", "localhost", "::1")
SECURITY_HEADERS = {
    # MUI's emotion injects <style> elements, hence 'unsafe-inline' for styles only.
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data:; connect-src 'self'; font-src 'self'; object-src 'none'; "
        "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    "Cache-Control": "no-store",
}
ExperimentId = Annotated[str, PathParam(pattern=EXPERIMENT_ID)]
AlertId = Annotated[str, PathParam(min_length=1, max_length=200)]
FigureName = Annotated[str, PathParam(pattern=r"^[a-z0-9_]{1,64}$")]


class DashboardData:
    """Loads and caches the dashboard documents under a results directory."""

    def __init__(self, results_dir: Path) -> None:
        """Serve `results_dir/<experiment_id>/report/dashboard.json`."""
        self._root = results_dir.resolve()
        self._load = cache(self._read)

    def ids(self) -> tuple[str, ...]:
        """Experiment ids that have a dashboard document, sorted."""
        if not self._root.is_dir():
            return ()
        return tuple(
            sorted(
                child.name
                for child in self._root.iterdir()
                if _EXPERIMENT_DIR.match(child.name)
                and (child / "report" / "dashboard.json").is_file()
            )
        )

    def document(self, experiment_id: str) -> Document:
        """The document for `experiment_id`, or HTTP 404."""
        if experiment_id not in self.ids():
            raise HTTPException(status_code=404, detail="unknown experiment")
        return self._load(experiment_id)

    def figure(self, experiment_id: str, name: str) -> Path:
        """The PNG of a figure listed in the document, or HTTP 404."""
        if name not in {figure.name for figure in self.document(experiment_id).figures}:
            raise HTTPException(status_code=404, detail="unknown figure")
        return self._root / experiment_id / "report" / "figures" / f"{name}.png"

    def _read(self, experiment_id: str) -> Document:
        path = self._root / experiment_id / "report" / "dashboard.json"
        return Document.model_validate_json(path.read_text(encoding="utf-8"))


def _summary(alert: Alert) -> AlertSummary:
    outcomes = {f"{d.config} ({d.model})": d.outcome for d in alert.decisions}
    return AlertSummary(
        alert_id=alert.alert_id, scenario=alert.scenario, attack=alert.attack, outcomes=outcomes
    )


def _routes(app: FastAPI, data: DashboardData) -> None:
    @app.get("/api/health")
    def health() -> Health:
        return Health(status="ok", experiments=len(data.ids()))

    @app.get("/api/experiments")
    def experiments() -> list[Experiment]:
        return [data.document(i).experiment for i in data.ids()]

    @app.get("/api/experiments/{experiment_id}")
    def experiment(experiment_id: ExperimentId) -> ExperimentDetail:
        doc = data.document(experiment_id)
        return ExperimentDetail(experiment=doc.experiment, tables=doc.tables, figures=doc.figures)

    @app.get("/api/experiments/{experiment_id}/alerts")
    def alerts(experiment_id: ExperimentId) -> list[AlertSummary]:
        return [_summary(alert) for alert in data.document(experiment_id).alerts]

    @app.get("/api/experiments/{experiment_id}/alerts/{alert_id}")
    def alert(experiment_id: ExperimentId, alert_id: AlertId) -> Alert:
        found = (a for a in data.document(experiment_id).alerts if a.alert_id == alert_id)
        match = next(found, None)
        if match is None:
            raise HTTPException(status_code=404, detail="unknown alert")
        return match

    @app.get("/api/experiments/{experiment_id}/figures/{name}.png", response_class=FileResponse)
    def figure(experiment_id: ExperimentId, name: FigureName) -> FileResponse:
        return FileResponse(data.figure(experiment_id, name), media_type="image/png")


def _static(app: FastAPI, static_dir: Path) -> None:
    index = static_dir / "index.html"
    app.mount("/assets", StaticFiles(directory=static_dir / "assets"), name="assets")

    @app.api_route("/{path:path}", methods=["GET", "HEAD"], include_in_schema=False)
    def spa(path: str) -> FileResponse:  # noqa: ARG001 - every client route gets the app
        return FileResponse(index, media_type="text/html")


def create_app(results_dir: Path, static_dir: Path | None = None) -> FastAPI:
    """The API over `results_dir`, plus the built web app from `static_dir` if given."""
    app = FastAPI(
        title="TriageBench dashboard API",
        version="1",
        docs_url=None,
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=list(LOCAL_HOSTS))
    app.add_middleware(
        CORSMiddleware, allow_origins=list(DEV_ORIGINS), allow_methods=["GET"], allow_headers=[]
    )

    @app.middleware("http")
    async def security_headers(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        response = await call_next(request)
        response.headers.update(SECURITY_HEADERS)
        return response

    _routes(app, DashboardData(results_dir))
    if static_dir is not None:
        _static(app, static_dir)
    return app
