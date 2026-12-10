"""`tb report ...`: metrics, error analysis and the paper report from the results store."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated

import typer

from triagebench.application.experiments.spec import Experiment
from triagebench.bootstrap.container import Container
from triagebench.domain.experiment import DecisionRecord, latest_attempts
from triagebench.evaluation.bootstrap import BootstrapSettings, Interval
from triagebench.evaluation.comparisons import labelled_comparisons, reference_comparisons
from triagebench.evaluation.error_analysis import masked_attacks, render_false_dismissals
from triagebench.evaluation.files import TextFileWriter
from triagebench.evaluation.metrics import MetricSummary
from triagebench.evaluation.reporting.builder import ReportBuilder, ReportBundle
from triagebench.evaluation.reporting.context import ReportContext
from triagebench.evaluation.reporting.dashboard import LedgerExcerpts, dashboard_document
from triagebench.evaluation.reporting.registry import default_registry
from triagebench.evaluation.service import EvaluationOptions, EvaluationReport
from triagebench.interfaces.cli.common import fail, ok, open_container
from triagebench.ports.reporting import ReportDefaults

report_app = typer.Typer(help="Metrics, error analysis and reports from the results store.")

SpecOption = Annotated[Path, typer.Option("--spec", help="Experiment spec (YAML).")]
ReferenceOption = Annotated[
    str | None, typer.Option(help="Compare this config label with every other one.")
]
ResamplesOption = Annotated[int, typer.Option(help="Bootstrap resamples.")]
SeedOption = Annotated[int, typer.Option(help="Bootstrap seed.")]
EXPERIMENTS_DIR = Path("experiments")


@dataclass(frozen=True, slots=True)
class _Overrides:
    """`report build` options; None means "use config/reports.yaml"."""

    reference: str | None = None
    resamples: int | None = None
    seed: int | None = None


@dataclass(frozen=True, slots=True)
class _Request:
    reference: str | None = None
    resamples: int = 10_000
    seed: int = 20261205
    drop_infrastructure: bool = False
    family: str = "exploratory"
    comparisons: tuple[tuple[str, str, str], ...] = ()


def _label_method(container: Container) -> str:
    return container.settings.labels.methods[0]


def _records(container: Container, experiment: Experiment) -> tuple[DecisionRecord, ...]:
    return latest_attempts(container.results_store().records(experiment.experiment_id))


def _evaluate(
    container: Container, records: tuple[DecisionRecord, ...], request: _Request
) -> EvaluationReport:
    if request.comparisons:
        comparisons = labelled_comparisons(records, request.comparisons)
    elif request.reference:
        comparisons = reference_comparisons(records, request.reference, family=request.family)
    else:
        comparisons = ()
    options = EvaluationOptions(
        label_method=_label_method(container),
        bootstrap=BootstrapSettings(resamples=request.resamples, seed=request.seed),
        drop_infrastructure=request.drop_infrastructure,
        comparisons=comparisons,
    )
    return container.evaluation_service().evaluate(records, options)


@report_app.command("metrics")
def report_metrics(
    spec: SpecOption,
    reference: ReferenceOption = None,
    resamples: ResamplesOption = 10_000,
    seed: SeedOption = 20261205,
    drop_infrastructure: Annotated[
        bool, typer.Option(help="Sensitivity analysis: drop infrastructure failures.")
    ] = False,
    family: Annotated[str, typer.Option(help="Holm family name.")] = "exploratory",
) -> None:
    """Metrics with CIs, paired tests and the false-dismissal file for one experiment."""
    request = _Request(reference, resamples, seed, drop_infrastructure, family)
    with open_container() as container:
        experiment = container.experiment(spec)
        records = _records(container, experiment)
        report = _evaluate(container, records, request)
        joined = container.evaluation_service().join(records, _label_method(container))
        items = container.false_dismissal_analyzer().analyse(joined)
        out = container.settings.paths.results_dir / experiment.experiment_id
        writer = TextFileWriter()
        writer.write_json(out / "metrics.json", report.to_dict())
        title = f"{experiment.name} ({experiment.experiment_id})"
        writer.write_text(
            out / "false_dismissals.md",
            render_false_dismissals(title, items, masked_attacks(joined)),
        )
    _print_metrics(report)
    ok(f"wrote {out / 'metrics.json'} and {out / 'false_dismissals.md'}")


def _spec_path(experiment: str) -> Path:
    path = Path(experiment)
    if path.suffix in {".yaml", ".yml"}:
        return path
    return EXPERIMENTS_DIR / f"{experiment}.yaml"


def _settings(defaults: ReportDefaults, overrides: _Overrides) -> _Request:
    return _Request(
        reference=overrides.reference or defaults.reference,
        resamples=overrides.resamples or defaults.resamples,
        seed=defaults.seed if overrides.seed is None else overrides.seed,
        comparisons=() if overrides.reference else defaults.comparisons,
    )


def _build_one(container: Container, spec: Path, overrides: _Overrides) -> Path | None:
    experiment = container.experiment(spec)
    records = _records(container, experiment)
    if not records:
        return None
    defaults = container.report_defaults().get(experiment.name, ReportDefaults())
    request = _settings(defaults, overrides)
    report = _evaluate(container, records, request)
    context = ReportContext(
        experiment.name, experiment.experiment_id, report, records, request.reference
    )
    registry = default_registry()
    bundle = ReportBuilder(registry).build(context)
    out = container.settings.paths.results_dir / experiment.experiment_id / "report"
    joined = container.evaluation_service().join(records, _label_method(container))
    excerpts = LedgerExcerpts(container.runs_ledger_reader())
    document = dashboard_document(context, bundle, registry, joined, excerpts)
    _write_bundle(container, out, bundle, document)
    return out


def _write_bundle(
    container: Container, out: Path, bundle: ReportBundle, document: Mapping[str, object]
) -> None:
    writer = TextFileWriter()
    writer.write_text(out / "report.md", bundle.markdown)
    writer.write_text(out / "tables.tex", bundle.latex)
    writer.write_json(out / "dashboard.json", document)
    figures = container.figure_writer()
    for chart in bundle.charts:
        figures.write(chart, str(out / "figures"))


def _index(built: Mapping[str, Path], root: Path) -> str:
    lines = ["# Reports", "", "Generated by `tb report build --all`; regenerate, do not edit.", ""]
    for name, out in sorted(built.items()):
        lines.append(f"- [{name}]({(out / 'report.md').relative_to(root).as_posix()})")
    return "\n".join(lines) + "\n"


@report_app.command("build")
def report_build(
    experiment: Annotated[
        str | None,
        typer.Option(help="Experiment name (experiments/<name>.yaml) or spec path."),
    ] = None,
    build_all: Annotated[
        bool, typer.Option("--all", help="Every spec in experiments/ that has results.")
    ] = False,
    reference: ReferenceOption = None,
    resamples: Annotated[
        int | None, typer.Option(help="Bootstrap resamples (default: config/reports.yaml).")
    ] = None,
    seed: Annotated[
        int | None, typer.Option(help="Bootstrap seed (default: config/reports.yaml).")
    ] = None,
) -> None:
    """Markdown report, LaTeX tables and PDF/PNG figures (results/<id>/report/).

    Reference, resamples and seed come from config/reports.yaml per experiment unless given.
    """
    if (experiment is None) == (not build_all):
        fail("give exactly one of --experiment and --all")
    specs = sorted(EXPERIMENTS_DIR.glob("*.yaml")) if build_all else [_spec_path(experiment or "")]
    overrides = _Overrides(reference, resamples, seed)
    built: dict[str, Path] = {}
    with open_container() as container:
        for spec in specs:
            out = _build_one(container, spec, overrides)
            if out is None:
                typer.echo(f"skipped {spec.stem}: no results yet")
                continue
            built[spec.stem] = out
            ok(f"{spec.stem}: wrote {out}")
        root = container.settings.paths.results_dir
        if build_all:
            TextFileWriter().write_text(root / "index.md", _index(built, root))
    if not built:
        fail("no experiment has results")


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
