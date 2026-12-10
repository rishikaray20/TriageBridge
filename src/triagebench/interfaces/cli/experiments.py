"""`tb experiment ...`: thin adapters over the Phase 3 services (reports: `reports.py`)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Annotated

import typer

from triagebench.application.doctor import needs_healthy_environment
from triagebench.application.experiments.estimate import Estimate
from triagebench.application.experiments.lock import TestRunPermission
from triagebench.application.experiments.plan import WorkPlan
from triagebench.application.experiments.runner import ProgressEvent, RunOptions
from triagebench.application.experiments.spec import Experiment
from triagebench.bootstrap.container import Container
from triagebench.domain.experiment import AlertSet
from triagebench.interfaces.cli.common import ok, open_container, print_doctor
from triagebench.interfaces.cli.test_sample import build_test_sample

experiment_app = typer.Typer(
    help="Experiments from experiments/*.yaml (resumable, ADR 0018).", no_args_is_help=True
)

experiment_app.command("test-sample")(build_test_sample)

SpecOption = Annotated[Path, typer.Option("--spec", help="Experiment spec (YAML).")]
MAX_HOURS_WITHOUT_ASKING = 8.0
EXIT_REFUSED = 2
EXIT_INTERRUPTED = 130


def _hours(seconds: float) -> str:
    return f"{seconds / 3600:.1f} h"


def _print_estimate(experiment: Experiment, estimate: Estimate) -> None:
    typer.echo(f"experiment {experiment.name} ({experiment.experiment_id})")
    for row in estimate.rows:
        source = f"measured n={row.samples}" if row.measured else "spec default"
        typer.echo(
            f"  {row.config.label:42} {row.config.model:14} remaining {row.remaining:4} "
            f"(cached {row.cached:3}, live {row.live:4})  "
            f"{row.seconds_per_alert:7.0f} s/live alert ({source})  {_hours(row.seconds)}"
        )
    hours = _hours(estimate.total_seconds)
    typer.echo(
        f"total remaining: {estimate.remaining_pairs} pairs "
        f"({estimate.cached_pairs} cached, {estimate.remaining_pairs - estimate.cached_pairs} "
        f"live), {hours}"
    )


def _print_status(plan: WorkPlan) -> None:
    typer.echo(f"pairs complete {plan.complete_pairs} / {plan.total_pairs}")
    for status in plan.statuses:
        typer.echo(
            f"  {status.config.label:42} {status.config.model:14} {status.complete:4}/"
            f"{status.total:<4} pending {status.pending} retries {status.retries} "
            f"exhausted {status.exhausted}"
        )


@experiment_app.command("estimate")
def experiment_estimate(spec: SpecOption) -> None:
    """Remaining pairs and estimated hours (measured seconds per alert where available)."""
    with open_container() as container:
        experiment = container.experiment(spec)
        results = container.results_store()
        forecast = container.cache_forecast(results, experiment)
        estimate = container.experiment_planner(results).estimate(experiment, forecast)
    _print_estimate(experiment, estimate)
    if estimate.exceeds(MAX_HOURS_WITHOUT_ASKING):
        typer.secho(f"over {MAX_HOURS_WITHOUT_ASKING:.0f} h: ask before running", fg="yellow")


@experiment_app.command("status")
def experiment_status(spec: SpecOption) -> None:
    """Per-config progress of an experiment."""
    with open_container() as container:
        experiment = container.experiment(spec)
        plan = container.experiment_planner(container.results_store()).plan(experiment)
    _print_status(plan)


@experiment_app.command("run")
def experiment_run(
    spec: SpecOption,
    workers: Annotated[
        int, typer.Option(help="Parallel decisions (Ollama is the bottleneck).")
    ] = 1,
    confirm_test: Annotated[
        bool, typer.Option("--confirm-test", help="Allow a test-sample run (ADR 0019).")
    ] = False,
    post_hoc: Annotated[
        bool, typer.Option("--post-hoc", help="Run although the test lock differs.")
    ] = False,
    accept_estimate: Annotated[
        bool, typer.Option("--accept-estimate", help="Run although the estimate exceeds 8 h.")
    ] = False,
    force: Annotated[
        bool, typer.Option("--force", help="Run although `tb env doctor` fails (ADR 0024).")
    ] = False,
) -> None:
    """Run (or resume) an experiment; Ctrl-C stops scheduling and keeps finished work."""
    with open_container() as container:
        experiment = container.experiment(spec)
        results = container.results_store()
        forecast = container.cache_forecast(results, experiment)
        estimate = container.experiment_planner(results).estimate(experiment, forecast)
        _print_estimate(experiment, estimate)
        if estimate.exceeds(MAX_HOURS_WITHOUT_ASKING) and not accept_estimate:
            typer.secho("estimate exceeds 8 h; rerun with --accept-estimate", fg="yellow")
            raise typer.Exit(code=EXIT_REFUSED)
        _require_doctor(container, experiment, force=force)
        permission = _permission(container, experiment, confirm_test, post_hoc=post_hoc)
        options = RunOptions(workers=workers, permission=permission, progress=_progress)
        report = container.experiment_runner(results).run(experiment, options)
    for key, value in report.summary().items():
        typer.echo(f"{key:24} {value}")
    if report.interrupted:
        typer.secho("interrupted: rerun the same command to resume", fg="yellow")
        if report.abandoned:
            os._exit(EXIT_INTERRUPTED)  # worker threads still hold abandoned decisions
        raise typer.Exit(code=EXIT_INTERRUPTED)
    ok(f"experiment {experiment.experiment_id} done")


def _require_doctor(container: Container, experiment: Experiment, *, force: bool) -> None:
    models = experiment.models_used()
    if not needs_healthy_environment(experiment.alert_set, models, container.chat_model_names()):
        return
    report = container.environment_doctor().diagnose()
    print_doctor(report)
    if report.passed:
        return
    if force:
        typer.secho("doctor failed; running anyway (--force): timings are suspect", fg="yellow")
        return
    typer.secho("doctor failed: fix the above or rerun with --force", fg="red")
    raise typer.Exit(code=EXIT_REFUSED)


def _permission(
    container: Container, experiment: Experiment, confirm_test: bool, *, post_hoc: bool
) -> TestRunPermission | None:
    if experiment.alert_set is not AlertSet.TEST_SAMPLE:
        return None
    return container.test_lock_service().authorize(
        experiment, confirm_test=confirm_test, post_hoc=post_hoc
    )


def _progress(event: ProgressEvent) -> None:
    typer.echo(
        f"[{event.done}/{event.total}] {event.config_label} {event.model} {event.alert_id} "
        f"-> {event.decision}  eta {_hours(event.eta_seconds)}"
    )
