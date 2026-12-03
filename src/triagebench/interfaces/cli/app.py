"""The `tb` command line. Each command is a thin adapter over one application service."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated

import typer

from triagebench.application.runs import RunReport
from triagebench.bootstrap.container import Container
from triagebench.bootstrap.logging import configure_logging, new_run_id
from triagebench.bootstrap.settings import Settings
from triagebench.domain.errors import TriageBenchError
from triagebench.domain.splits import SplitName
from triagebench.interfaces.cli.progress import ConsoleProgress
from triagebench.ports.system import ServiceHealth

app = typer.Typer(help="TriageBench-Local: local LLM SOC-triage benchmark.", no_args_is_help=True)
env_app = typer.Typer(help="Local environment checks.", no_args_is_help=True)
lab_app = typer.Typer(help="The local OpenSearch lab (docker compose).", no_args_is_help=True)
data_app = typer.Typer(help="Datasets: download, ingest, labels, report.", no_args_is_help=True)
labels_app = typer.Typer(
    help="Ground-truth labels (stored outside the SIEM).", no_args_is_help=True
)
splits_app = typer.Typer(help="Frozen evaluation splits.", no_args_is_help=True)
triage_app = typer.Typer(
    help="Triage dev alerts with a strategy (decision support only).", no_args_is_help=True
)
ledger_app = typer.Typer(help="Investigation ledgers.", no_args_is_help=True)
baselines_app = typer.Typer(
    help="Classical baselines (train on dev scenarios).", no_args_is_help=True
)
app.add_typer(env_app, name="env")
app.add_typer(lab_app, name="lab")
app.add_typer(data_app, name="data")
data_app.add_typer(labels_app, name="labels")
app.add_typer(splits_app, name="splits")
app.add_typer(baselines_app, name="baselines")
app.add_typer(triage_app, name="triage")
app.add_typer(ledger_app, name="ledger")

StrategyOption = Annotated[str, typer.Option("--strategy", help="Name in config/strategies.yaml.")]
ModelOption = Annotated[
    str, typer.Option("--model", help="Name in config/models.yaml (ignored by baselines).")
]
ScenarioOption = Annotated[str, typer.Option("--scenario", "-s", help="Scenario name.")]


@contextmanager
def _container() -> Iterator[Container]:
    """Load settings, configure logging and yield a container; map project errors to exit 1."""
    settings = Settings()
    configure_logging(settings.logging, new_run_id())
    try:
        with Container(settings) as container:
            yield container
    except TriageBenchError as exc:
        typer.secho(f"error: {exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=1) from exc


def _ok(message: str) -> None:
    typer.secho(message, fg=typer.colors.GREEN)


@env_app.command("check")
def env_check() -> None:
    """Check that docker, compose, git, python, uv, node, npm and ollama are installed."""
    with _container() as container:
        report = container.environment_service().check()
    for tool in report.tools:
        status = tool.version if tool.found else f"MISSING - install: {tool.hint}"
        typer.echo(f"{tool.name:15} {status}")
    if not report.all_found:
        raise typer.Exit(code=1)


@lab_app.command("up")
def lab_up(
    dashboards: Annotated[bool, typer.Option(help="Also start OpenSearch Dashboards.")] = False,
) -> None:
    """Start the lab and wait until it is healthy."""
    with _container() as container:
        status = container.lab_service().up(with_dashboards=dashboards)
    _print_lab(status.services)
    if not status.healthy:
        raise typer.Exit(code=1)


@lab_app.command("down")
def lab_down() -> None:
    """Stop the lab (data volumes are kept)."""
    with _container() as container:
        container.lab_service().down()
    _ok("lab stopped")


@lab_app.command("status")
def lab_status() -> None:
    """Show the health of each lab service; exit 1 unless all are healthy."""
    with _container() as container:
        status = container.lab_service().status()
    _print_lab(status.services)
    if not status.healthy:
        raise typer.Exit(code=1)


def _print_lab(services: tuple[ServiceHealth, ...]) -> None:
    if not services:
        typer.secho("no lab services are running (try `tb lab up`)", fg=typer.colors.YELLOW)
    for service in services:
        colour = typer.colors.GREEN if service.healthy else typer.colors.RED
        state = "healthy" if service.healthy else "UNHEALTHY"
        typer.secho(f"{service.name:12} {state}  {service.detail}", fg=colour)


@data_app.command("download")
def data_download(
    scenario: ScenarioOption,
    allow_large: Annotated[
        bool, typer.Option("--allow-large", help="Allow more than the download budget.")
    ] = False,
) -> None:
    """Download, verify (MD5) and unpack one scenario plus the shared AIT-ADS files."""
    with _container() as container:
        reports = container.download_service(ConsoleProgress()).download(
            [scenario], allow_over_budget=allow_large
        )
    for report in reports:
        action = (
            "already present" if report.skipped else f"downloaded {report.downloaded_bytes:,} B"
        )
        typer.echo(f"{report.artifact.name:32} {action}, MD5 verified")
    _ok(f"{scenario}: ready")


@data_app.command("ingest")
def data_ingest(
    scenario: ScenarioOption,
    restart: Annotated[bool, typer.Option(help="Ignore checkpoints and re-ingest.")] = False,
    telemetry: Annotated[bool, typer.Option(help="Ingest telemetry.")] = True,
    alerts: Annotated[bool, typer.Option(help="Load alerts.")] = True,
) -> None:
    """Ingest telemetry into telemetry-<scenario> and alerts into alerts-<scenario>."""
    with _container() as container:
        target = container.catalog.get(scenario)
        progress = ConsoleProgress()
        if telemetry:
            report = container.telemetry_ingestion_service(progress).ingest(target, restart=restart)
            typer.echo(
                f"telemetry: {report.events:,} events from {report.files_ingested} files "
                f"({report.files_resumed} resumed); lines {report.lines:,}, skipped "
                f"{report.skipped:,}, unparsed {report.unparsed:,}, out of window "
                f"{report.out_of_window:,}, failed writes {report.failed_writes:,}"
            )
            for dataset, count in sorted(report.events_by_dataset.items()):
                typer.echo(f"  {dataset:16} {count:,}")
            if report.files_without_parser:
                typer.echo(f"  files without a parser: {len(report.files_without_parser)}")
        if alerts:
            loaded = container.alert_loading_service(progress).load(target)
            typer.echo(f"alerts: {loaded.written:,} loaded {loaded.by_source_system}")
    _ok(f"{scenario}: ingested")


@labels_app.command("build")
def labels_build(scenario: ScenarioOption) -> None:
    """Build ground-truth labels for every configured method (stored in SQLite only)."""
    with _container() as container:
        reports = container.label_build_service().build(container.catalog.get(scenario))
    for report in reports:
        typer.echo(
            f"{report.method_version:14} alerts {report.alerts:,}  attack {report.attack:,}  "
            f"benign {report.benign:,}"
        )
    _ok(f"{scenario}: labels built")


@data_app.command("report")
def data_report(
    scenario: Annotated[
        list[str] | None, typer.Option("--scenario", "-s", help="Repeatable; default: all loaded.")
    ] = None,
) -> None:
    """Write docs/data_report.md with alert, label, rule and time-span statistics."""
    with _container() as container:
        names = scenario or list(container.loaded_scenarios())
        report, location = container.data_report_service().build_and_write(names)
    for item in report.scenarios:
        typer.echo(
            f"{item.scenario:16} alerts {item.alerts:,}  attack {item.attack:,}  benign "
            f"{item.benign:,}  unlabelled {item.unlabelled:,}  ({item.attack_ratio:.1%} attack)"
        )
    _ok(f"report written to {location}")
    if not all(item.is_consistent for item in report.scenarios):
        raise typer.Exit(code=1)


@splits_app.command("freeze")
def splits_freeze() -> None:
    """Freeze config/splits.yaml into a hashed manifest (config/splits.lock)."""
    with _container() as container:
        result = container.split_freeze_service().freeze()
    manifest = result.manifest
    typer.echo(f"dev:  {', '.join(manifest.dev_scenarios)}")
    typer.echo(f"test: {', '.join(manifest.test_scenarios)}")
    sample = manifest.dev_sample_alert_ids
    typer.echo(f"dev sample: {len(sample)} alerts from {manifest.dev_sample_scenario}")
    _ok(f"frozen, sha256 {result.content_hash}")


@splits_app.command("verify")
def splits_verify(
    allow_split_change: Annotated[
        bool, typer.Option("--allow-split-change", help="Accept a changed manifest.")
    ] = False,
) -> None:
    """Check that the frozen splits are unchanged."""
    with _container() as container:
        manifest = container.split_guard().verify(allow_change=allow_split_change)
    _ok(f"splits verified, sha256 {manifest.content_hash()}")


@triage_app.command("one")
def triage_one(
    alert_id: Annotated[str, typer.Option("--alert-id", help="A dev-split alert id.")],
    strategy: StrategyOption,
    model: ModelOption = "llama3.2:3b",
) -> None:
    """Triage one dev alert; print decision, rationale, gate result and ledger path."""
    with _container() as container:
        report = container.triage_run_service().one(alert_id, strategy, model)
    outcome = report.outcomes[0]
    typer.echo(f"decision:  {outcome.decision.upper()}" + (" (forced)" if outcome.forced else ""))
    if outcome.forced:
        typer.echo(f"forced by: {outcome.forced_reason}")
    typer.echo(f"rationale: {outcome.rationale}")
    if outcome.gate is not None:
        gate = "passed" if outcome.gate.passed else "failed: " + ", ".join(outcome.gate.unmet)
        typer.echo(f"gate:      {gate}")
    typer.echo(
        f"steps {outcome.steps}  tokens {outcome.prompt_tokens}+{outcome.completion_tokens}  "
        f"{outcome.seconds:.1f} s  parse failures {outcome.parse_failures}"
    )
    _ok(f"ledger: {report.ledger_location}")


@triage_app.command("sample")
def triage_sample(
    strategy: StrategyOption,
    model: ModelOption = "llama3.2:3b",
    split: Annotated[
        SplitName, typer.Option("--split", help="Only dev in Phase 2.")
    ] = SplitName.DEV,
    n: Annotated[int, typer.Option("--n", help="Alerts from the frozen dev sample.")] = 20,
) -> None:
    """Triage the first n alerts of the frozen dev sample (same alerts for every strategy)."""
    with _container() as container:
        report = container.triage_run_service().sample(
            split, n, strategy, model, progress=ConsoleProgress()
        )
    _print_run(report)


def _print_run(report: RunReport) -> None:
    for outcome in report.outcomes:
        forced = f" forced: {outcome.forced_reason}" if outcome.forced else ""
        typer.echo(
            f"{outcome.alert_id:22} {outcome.decision:8} steps {outcome.steps:2}  "
            f"{outcome.seconds:7.1f} s{forced}"
        )
    for key, value in report.summary().items():
        typer.echo(f"{key:24} {value}")
    _ok(f"ledger: {report.ledger_location}")


@ledger_app.command("verify")
def ledger_verify(
    location: Annotated[str, typer.Argument(help="Path of a run ledger (.jsonl).")],
) -> None:
    """Recompute a ledger's hash chain; exit 1 if any entry was changed."""
    with _container() as container:
        result = container.ledger_reader().verify(location)
    if not result.valid:
        typer.secho(
            f"BROKEN at line {result.first_bad_line}: {result.reason}",
            fg=typer.colors.RED,
            err=True,
        )
        raise typer.Exit(code=1)
    _ok(f"ledger valid: {result.entries} entries")


@baselines_app.command("train")
def baselines_train() -> None:
    """Train the GBDT baseline and tune the severity threshold on dev scenarios (ADR 0016)."""
    with _container() as container:
        report = container.baseline_training_service().train()
    for line in report.lines():
        typer.echo(line)
    _ok(f"baseline model {report.model_hash}")


def main() -> None:
    """Entry point for the `tb` script and `python -m triagebench`."""
    app()
