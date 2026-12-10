"""Report tables, figures, registry and builder from synthetic records (ADR 0026)."""

from __future__ import annotations

from dataclasses import replace

import pytest

from tests.fakes import InMemoryGroundTruthRepository
from tests.fakes_evaluation import record
from triagebench.domain.chart import ChartKind
from triagebench.domain.errors import ConfigurationError, InvariantViolationError
from triagebench.domain.experiment import DecisionRecord
from triagebench.domain.ground_truth import GroundTruthLabel
from triagebench.evaluation.bootstrap import BootstrapSettings
from triagebench.evaluation.paired import PairingMode
from triagebench.evaluation.reporting.builder import ReportBuilder
from triagebench.evaluation.reporting.context import ReportContext, rate_ci
from triagebench.evaluation.reporting.figures import (
    AblationForestFigure,
    LatencyFigure,
    ModelComparisonFigure,
    TradeoffFigure,
)
from triagebench.evaluation.reporting.registry import ReportRegistry, default_registry
from triagebench.evaluation.reporting.sections import (
    ComparisonTable,
    LatencyTable,
    SummaryTable,
)
from triagebench.evaluation.reporting.tables import Table, latex_table, markdown_table
from triagebench.evaluation.service import (
    ComparisonRequest,
    EvaluationOptions,
    EvaluationService,
)

pytestmark = pytest.mark.unit

METHOD = "m-v1"
# a1, a2 attacks; b1, b2 benign.
TRUTH = {"a1": True, "a2": True, "b1": False, "b2": False}
FAST = BootstrapSettings(resamples=200, seed=7)
# (config, label, model): escalated alerts. react dismisses a2 (FNR 1/2) and b1, b2;
# es escalates everything (FNR 0, escalation 1).
PLAN = {
    ("cfg-r", "react", "m-small"): {"a1"},
    ("cfg-e", "es", "m-small"): {"a1", "a2", "b1", "b2"},
    ("cfg-r2", "react", "m-big"): {"a1", "a2"},
}


def _repo() -> InMemoryGroundTruthRepository:
    repo = InMemoryGroundTruthRepository()
    repo.save_labels(
        GroundTruthLabel(a, "lab", attack, "synthetic", METHOD, "scan" if attack else None)
        for a, attack in TRUTH.items()
    )
    return repo


def _records(models: tuple[str, ...] = ("m-small", "m-big")) -> tuple[DecisionRecord, ...]:
    out = []
    for (config, label, model), escalated in PLAN.items():
        if model not in models:
            continue
        for index, alert in enumerate(TRUTH):
            base = record(alert, escalate=alert in escalated, config=config, label=label)
            # One cached replay (2 s) per config; live decisions take 100 s and up.
            out.append(replace(base, model=model, seconds=2.0 if index == 0 else 100.0 * index))
    return tuple(out)


def _context(
    models: tuple[str, ...] = ("m-small", "m-big"),
    *,
    comparisons: tuple[ComparisonRequest, ...] = (),
    reference: str | None = None,
) -> ReportContext:
    records = _records(models)
    options = EvaluationOptions(METHOD, FAST, comparisons=comparisons)
    report = EvaluationService(_repo()).evaluate(records, options)
    return ReportContext("exp_one", "exp-1", report, records, reference)


class TestTables:
    def test_summary_rows_by_hand(self) -> None:
        table = SummaryTable().build(_context())
        assert table is not None
        rows = {(row[0], row[1]): row for row in table.rows}
        react = rows[("react", "m-small")]
        assert react[2] == "4"
        assert react[3].startswith("0.50 [")  # FNR 1 of 2 attacks
        assert react[4].startswith("0.25 [")  # escalated 1 of 4
        assert react[6] == "0"
        assert react[7] == "same"
        assert rows[("es", "m-small")][3].startswith("0.00 [")

    def test_comparisons_only_when_requested(self) -> None:
        assert ComparisonTable().build(_context()) is None
        request = ComparisonRequest("cfg-e", "cfg-r", PairingMode.FALSE_DISMISSAL, "f")
        table = ComparisonTable().build(_context(("m-small",), comparisons=(request,)))
        assert table is not None
        ((a, b, mode, only_a, only_b, _, _),) = table.rows
        assert (a, b, mode) == ("es (m-small)", "react (m-small)", "false_dismissal")
        assert (only_a, only_b) == ("1", "0")  # only es catches a2

    def test_latency_uses_the_summary_distribution(self) -> None:
        table = LatencyTable().build(_context(("m-small",)))
        assert table is not None
        # Configurations come in config-id order (cfg-e, cfg-r); median of 2, 100, 200, 300.
        assert [row[:3] for row in table.rows] == [
            ("es", "m-small", "150"),
            ("react", "m-small", "150"),
        ]

    def test_rate_ci_without_interval(self) -> None:
        assert rate_ci(None, None) == "n/a"
        assert rate_ci(0.5, None) == "0.50"


class TestRendering:
    TABLE = Table(
        name="t_1",
        caption="50% of <b>x_y</b> & more",
        columns=("Name", "Rate"),
        rows=(("a|b_c", "0.50 [0.10, 0.90]"),),
        numeric=(False, True),
    )

    def test_markdown_escapes_every_cell(self) -> None:
        text = markdown_table(self.TABLE)
        assert text.splitlines()[1] == "|---|---:|"
        assert r"a\|b\_c" in text
        assert r"0.50 \[0.10, 0.90\]" in text

    def test_latex_is_booktabs_and_escaped(self) -> None:
        text = latex_table(self.TABLE, "exp-1")
        assert r"\begin{tabular}{lr}" in text
        assert [line for line in text.splitlines() if "rule" in line] == [
            r"\toprule",
            r"\midrule",
            r"\bottomrule",
        ]
        assert r"\caption{50\% of <b>x\_y</b> \& more}" in text
        assert r"\label{tab:exp-1-t_1}" in text
        assert r"a|b\_c & 0.50 [0.10, 0.90] \\" in text

    @pytest.mark.parametrize("prefix", ["a b", "x}\\input{y", ""])
    def test_unsafe_label_prefix_is_refused(self, prefix: str) -> None:
        with pytest.raises(InvariantViolationError):
            latex_table(self.TABLE, prefix)

    def test_table_invariants(self) -> None:
        with pytest.raises(InvariantViolationError, match="cells"):
            Table("t", "c", ("a", "b"), (("1",),), (False, False))
        with pytest.raises(InvariantViolationError, match="name"):
            Table("../t", "c", ("a",), (), (False,))


class TestFigures:
    def test_tradeoff_has_one_series_per_model_with_both_cis(self) -> None:
        chart = TradeoffFigure().build(_context())
        assert chart is not None
        assert chart.kind is ChartKind.SCATTER
        assert [s.name for s in chart.series] == ["m-small", "m-big"]
        es, react = chart.series[0].points
        assert (es.label, es.x, es.y) == ("es", 1.0, 0.0)
        assert (react.label, react.x, react.y) == ("react", 0.25, 0.5)
        assert react.x_low is not None
        assert react.y_high is not None

    def test_model_figure_needs_two_models(self) -> None:
        assert ModelComparisonFigure().build(_context(("m-small",))) is None
        chart = ModelComparisonFigure().build(_context())
        assert chart is not None
        labels = [p.label for s in chart.series for p in s.points]
        assert labels == ["es (m-small)", "react (m-small)", "react (m-big)"]

    def test_forest_is_single_model_with_reference_line(self) -> None:
        assert AblationForestFigure().build(_context()) is None
        chart = AblationForestFigure().build(_context(("m-small",), reference="es"))
        assert chart is not None
        assert chart.reference_x == 0.0
        assert chart.note == "Line: es."
        plain = AblationForestFigure().build(_context(("m-small",)))
        assert plain is not None
        assert plain.reference_x is None

    def test_latency_leaves_out_cached_replays(self) -> None:
        chart = LatencyFigure().build(_context(("m-small",)))
        assert chart is not None
        assert chart.kind is ChartKind.DISTRIBUTION
        assert {s.name: s.values for s in chart.series} == {
            "es (m-small)": (100.0, 200.0, 300.0),
            "react (m-small)": (100.0, 200.0, 300.0),
        }

    def test_latency_without_live_records_is_none(self) -> None:
        context = _context(("m-small",))
        cached = tuple(replace(r, seconds=1.0) for r in context.records)
        assert LatencyFigure().build(replace(context, records=cached)) is None


class TestRegistryAndBuilder:
    def test_duplicate_names_are_refused(self) -> None:
        with pytest.raises(ConfigurationError, match="summary"):
            ReportRegistry(tables=(SummaryTable(), SummaryTable()))
        with pytest.raises(ConfigurationError, match="latency"):
            ReportRegistry(figures=(LatencyFigure(), LatencyFigure()))

    def test_default_registry_order(self) -> None:
        registry = default_registry()
        assert [t.name for t in registry.tables] == ["summary", "comparisons", "latency"]
        assert [f.name for f in registry.figures] == [
            "tradeoff",
            "models",
            "ablation_forest",
            "latency",
        ]

    def test_bundle_is_deterministic_and_complete(self) -> None:
        builder = ReportBuilder(default_registry())
        bundle = builder.build(_context())
        assert bundle == builder.build(_context())
        assert [c.name for c in bundle.charts] == ["tradeoff", "models", "latency"]
        assert bundle.markdown.startswith(r"# exp\_one" + "\n")
        assert "## Summary" in bundle.markdown
        assert "## Comparisons" not in bundle.markdown
        assert "![exp\\_one: seconds per decision](figures/latency.png)" in bundle.markdown
        assert bundle.markdown.endswith("\n")
        assert bundle.latex.count(r"\begin{table}") == 2
        assert r"\label{tab:exp-1-summary}" in bundle.latex
