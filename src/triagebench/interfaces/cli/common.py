"""Shared CLI helpers: the container context and coloured output."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import NoReturn

import typer

from triagebench.application.doctor import DoctorReport
from triagebench.bootstrap.container import Container
from triagebench.bootstrap.logging import configure_logging, new_run_id
from triagebench.bootstrap.settings import Settings
from triagebench.domain.errors import TriageBenchError
from triagebench.ports.system import CheckState

_STATE_COLOURS = {
    CheckState.PASS: typer.colors.GREEN,
    CheckState.WARN: typer.colors.YELLOW,
    CheckState.FAIL: typer.colors.RED,
}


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


def fail(message: str) -> NoReturn:
    """Print an error line and exit with code 1."""
    typer.secho(f"error: {message}", fg=typer.colors.RED, err=True)
    raise typer.Exit(code=1)


def print_doctor(report: DoctorReport) -> None:
    """One coloured line per doctor check, with the fix hint under failures and warnings."""
    for check in report.checks:
        typer.secho(
            f"{check.state.upper():5} {check.name:11} {check.detail}",
            fg=_STATE_COLOURS[check.state],
        )
        if check.hint:
            typer.echo(f"      fix: {check.hint}")
    verdict = "PASS" if report.passed else "FAIL"
    typer.secho(f"doctor: {verdict}", fg=typer.colors.GREEN if report.passed else typer.colors.RED)
