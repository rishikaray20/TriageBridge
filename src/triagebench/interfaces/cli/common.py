"""Shared CLI helpers: the container context and coloured output."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

import typer

from triagebench.bootstrap.container import Container
from triagebench.bootstrap.logging import configure_logging, new_run_id
from triagebench.bootstrap.settings import Settings
from triagebench.domain.errors import TriageBenchError


@contextmanager
def open_container() -> Iterator[Container]:
    """Load settings, configure logging and yield a container; map project errors to exit 1."""
    settings = Settings()
    configure_logging(settings.logging, new_run_id())
    try:
        with Container(settings) as container:
            yield container
    except TriageBenchError as exc:
        typer.secho(f"error: {exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=1) from exc


def ok(message: str) -> None:
    """Print a success line."""
    typer.secho(message, fg=typer.colors.GREEN)
