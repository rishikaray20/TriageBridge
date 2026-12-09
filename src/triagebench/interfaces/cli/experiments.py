"""`tb experiment ...` and `tb report ...`: thin adapters over the Phase 3 services."""

from __future__ import annotations

import os
from collections.abc import Mapping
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
from triagebench.domain.experiment import AlertSet, latest_attempts
from triagebench.evaluation.bootstrap import BootstrapSettings, Interval
from triagebench.evaluation.comparisons import reference_comparisons
from triagebench.evaluation.error_analysis import masked_attacks, render_false_dismissals
from triagebench.evaluation.files import TextFileWriter
from triagebench.evaluation.metrics import MetricSummary
from triagebench.evaluation.service import EvaluationOptions, EvaluationReport
from triagebench.interfaces.cli.common import ok, open_container, print_doctor

experiment_app = typer.Typer(
    help="Experiments from experiments/*.yaml (resumable, ADR 0018).", no_args_is_help=True
)
report_app = typer.Typer(help="Metrics and error analysis from the results store.")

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


@report_app.command("metrics")
def report_metrics(
    spec: SpecOption,
    reference: Annotated[
        str | None, typer.Option(help="Compare this config label with every other one.")
    ] = None,
    resamples: Annotated[int, typer.Option(help="Bootstrap resamples.")] = 10_000,
    seed: Annotated[int, typer.Option(help="Bootstrap seed.")] = 20261205,
    drop_infrastructure: Annotated[
        bool, typer.Option(help="Sensitivity analysis: drop infrastructure failures.")
    ] = False,
    family: Annotated[str, typer.Option(help="Holm family name.")] = "exploratory",
) -> None:
    """Metrics with CIs, paired tests and the false-dismissal file for one experiment."""
    with open_container() as container:
        experiment = container.experiment(spec)
        records = latest_attempts(container.results_store().records(experiment.experiment_id))
        method = container.settings.labels.methods[0]
        comparisons = reference_comparisons(records, reference, family=family) if reference else ()
        options = EvaluationOptions(
            label_method=method,
            bootstrap=BootstrapSettings(resamples=resamples, seed=seed),
            drop_infrastructure=drop_infrastructure,
            comparisons=comparisons,
        )
        report = container.evaluation_service().evaluate(records, options)
        joined = container.evaluation_service().join(records, method)
        items = container.false_dismissal_analyzer().analyse(joined)
        masked = masked_attacks(joined)
        out = container.settings.paths.results_dir / experiment.experiment_id
        writer = TextFileWriter()
        writer.write_json(out / "metrics.json", report.to_dict())
        title = f"{experiment.name} ({experiment.experiment_id})"
        writer.write_text(
            out / "false_dismissals.md", render_false_dismissals(title, items, masked)
        )
    _print_metrics(report)
    ok(f"wrote {out / 'metrics.json'} and {out / 'false_dismissals.md'}")


def _rate(value: float | None, interval: Interval | None = None) -> str:
    if value is None:
        return "  n/a"
    text = f"{value:5.2f}"
    return f"{text} [{interval.low:.2f}, {interval.high:.2f}]" if interval else text


def _print_summary(
    label: str, model: str, summary: MetricSummary, ci: Mapping[str, Interval | None]
) -> None:
    c = summary.confusion
    typer.echo(
        f"{label:40} {model:12} {c.n:4} {_rate(c.fnr, ci.get('fnr')):>19} "
        f"{_rate(c.escalation_rate, ci.get('escalation_rate')):>19} {_rate(c.f1)}"
    )


def _print_metrics(report: EvaluationReport) -> None:
    typer.echo(f"{'config':40} {'model':12} {'n':>4} {'FNR [95% CI]':>19} {'escalation':>19} F1")
    by_id = {}
    for config in report.configs:
        by_id[config.config_id] = f"{config.label}@{config.model}"
        _print_summary(config.label, config.model, config.summary, config.intervals)
        decided = config.excluding_system_forced
        if decided is not None and config.summary.system_forced:
            note = f"  excl. {config.summary.system_forced} system-forced"
            _print_summary(note, "", decided, config.excluding_intervals or {})
    for row in report.comparisons:
        k = row.counts
        typer.echo(
            f"{by_id.get(row.request.config_a)} vs {by_id.get(row.request.config_b)}: "
            f"only A {k.only_a}, only B {k.only_b}, p {k.p_value:.4f}, Holm {row.p_holm:.4f}"
        )
