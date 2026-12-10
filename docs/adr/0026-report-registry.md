# 0026. Report building: tables and figures in a registry

Date: 2026-12-10. Status: accepted (final build, Step 7).

## Context

The paper needs the same numbers as Markdown (repository), LaTeX (paper) and figures
(paper and dashboard), and the rule is that every number is regenerated from the stores,
never typed. `tb report metrics` wrote `metrics.json` and the false-dismissal file only.

## Decision

- **`tb report build --experiment <name|spec>` and `--all`** write
  `results/<experiment_id>/report/report.md`, `tables.tex` (booktabs) and
  `figures/<name>.pdf|png`; `--all` also writes `results/index.md` and skips experiments
  without results.
- **Registry.** Each table (`SummaryTable`, `ComparisonTable`, `LatencyTable`) and each figure
  (`TradeoffFigure`, `ModelComparisonFigure`, `AblationForestFigure`, `LatencyFigure`) is a
  class with `name` and `build(context)`, returning None when the experiment has nothing for
  it (no comparisons, one model, no live decisions). `ReportRegistry` refuses duplicate
  names; a new table or figure is a new class registered in `default_registry()`.
- **Layers.** Figures produce plain chart data (`domain/chart.py`); a `FigureWriter` port
  (`ports/reporting.py`) is implemented with matplotlib in `adapters/reporting/`. The
  `ReportBuilder` (`evaluation/reporting/`) returns an in-memory bundle; only the CLI writes
  files. The dashboard can draw the same chart data later.
- **Settings per experiment.** `config/reports.yaml` (versioned) holds the reference
  configuration, resamples and seed each experiment was first reported with, so `--all`
  reproduces every committed number. Command-line options override it.
- **Figures.** Colour-blind-safe palette validated with the dataviz validator, fixed slot
  order, a marker shape per series, direct point labels, legend outside the axes, no
  timestamps in the files (byte-identical for equal data). Details and checks:
  `docs/notes/report_figures.md`.
- **Escaping.** Every cell, caption and title goes through `evaluation/escape.py`
  (ADR 0025); LaTeX labels and file names are validated identifiers instead.

## Consequences

- The `report` commands moved to `interfaces/cli/reports.py`; `report metrics` behaves as
  before.
- Regenerating the committed `metrics.json` files added the Milestone 2 fields
  (`system_forced`, `excluding_system_forced`) and changed no existing value; the
  false-dismissal files changed only by escaping.

## Addendum (2026-12-10): pre-registered comparison families

`reference` compares one configuration with every other configuration of the same model.
For the confirmatory test run that is wrong twice: the challenger would join the
confirmatory Holm family (H3 is a separate family), and the qwen3:1.7b pair has
different labels (`evidence_sufficient-qwen3`, `react-qwen3`), so it would be dropped
silently. `config/reports.yaml` (version 2) therefore accepts `comparisons`: explicit
`(a, b, family)` pairs by config label, which replace the reference comparisons. A label
without records is an error, never a silent omission. `t1_confirmatory` lists the five
confirmatory comparisons of `docs/preregistration.md` section 5 and H3 as family `h3`; a
unit test checks the list against the pre-registration. Existing reports are byte-identical.
