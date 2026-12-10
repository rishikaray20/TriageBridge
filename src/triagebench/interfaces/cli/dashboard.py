"""`tb dashboard ...`: serve the read-only dashboard and export its OpenAPI document."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated

import typer
import uvicorn

from triagebench.interfaces.api.app import create_app
from triagebench.interfaces.cli.common import fail, ok

dashboard_app = typer.Typer(help="Read-only results dashboard (ADR 0027).", no_args_is_help=True)

ResultsOption = Annotated[Path, typer.Option(help="Results directory (tb report build).")]
LOOPBACK = "127.0.0.1"
# Inside a container the server must listen on all interfaces of the container; the port
# is then published on the host's 127.0.0.1 only (docker-compose.yml, profile demo).
CONTAINER_BIND = "0.0.0.0"  # noqa: S104 - container-internal; published on 127.0.0.1


@dashboard_app.command("serve")
def serve(
    results: ResultsOption = Path("results"),
    static: Annotated[
        Path | None, typer.Option(help="Built web app (web/dist); omit for the API only.")
    ] = None,
    port: Annotated[int, typer.Option(min=1024, max=65535)] = 8000,
    container: Annotated[
        bool, typer.Option(help="Listen inside a container (publish on 127.0.0.1 only).")
    ] = False,
) -> None:
    """Serve the dashboard on 127.0.0.1 (read-only; no Ollama, OpenSearch or datasets)."""
    if static is not None and not (static / "index.html").is_file():
        fail(f"{static} has no index.html; build the web app first (npm run build in web/)")
    host = CONTAINER_BIND if container else LOOPBACK
    ok(f"dashboard on http://127.0.0.1:{port}/ (results: {results})")
    uvicorn.run(
        create_app(results, static), host=host, port=port, server_header=False, log_level="info"
    )


@dashboard_app.command("openapi")
def openapi(
    out: Annotated[Path, typer.Option(help="Where to write the OpenAPI JSON.")] = Path(
        "web/openapi.json"
    ),
) -> None:
    """Write the API's OpenAPI document (input of openapi-typescript)."""
    document = create_app(Path("results")).openapi()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(document, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n"
    )
    ok(f"wrote {out}")
