"""Renders the data report as Markdown (`docs/data_report.md`)."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from triagebench.domain.report import DataReport, LabelledCount, ScenarioReport

_TOP_RULES = 25


class MarkdownDataReportWriter:
    """`DataReportWriter` that writes one Markdown file."""

    def __init__(self, path: Path) -> None:
        """Write the report to `path`."""
        self._path = path

    def write(self, report: DataReport) -> str:
        """Render and save `report`; return the file path."""
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._path.write_text(render(report), encoding="utf-8")
        return str(self._path)


def render(report: DataReport) -> str:
    """Return the report as Markdown text."""
    lines = [
        "# Data report",
        "",
        f"Generated {report.generated_at.isoformat(timespec='seconds')} by `tb data report`.",
        "Counts cover the alerts loaded into the SIEM. Labels come from the ground-truth",
        "repository; see [labelling.md](labelling.md).",
        "",
        "## Headline (primary labels)",
        "",
        *_headline(report.scenarios),
    ]
    if report.secondary:
        lines += ["", "## Secondary labelling methods", "", *_headline(report.secondary)]
    for scenario in report.scenarios:
        lines += ["", *_scenario_section(scenario)]
    return "\n".join(lines) + "\n"


def _headline(reports: Sequence[ScenarioReport]) -> list[str]:
    header = (
        "Scenario | Method | Alerts | Attack | Benign | Unlabelled | Attack % | Consistent | Span"
    )
    rows = [f"| {header} (UTC) |", "|---|---|---:|---:|---:|---:|---:|---|---|"]
    for item in reports:
        span = (
            f"{item.span.start:%Y-%m-%d %H:%M} to {item.span.end:%Y-%m-%d %H:%M}"
            if item.span
            else "-"
        )
        rows.append(
            f"| {item.scenario} | {item.label_method} | {item.alerts:,} | {item.attack:,} | "
            f"{item.benign:,} | {item.unlabelled:,} | {item.attack_ratio:.1%} | "
            f"{'yes' if item.is_consistent else 'NO'} | {span} |"
        )
    return rows


def _scenario_section(report: ScenarioReport) -> list[str]:
    return [
        f"## {report.scenario}",
        "",
        "### By source system",
        "",
        *_counts_table(report.by_source, with_description=False),
        "",
        f"### By rule (top {_TOP_RULES} of {len(report.by_rule)})",
        "",
        *_counts_table(report.by_rule[:_TOP_RULES], with_description=True),
        "",
        "### By rule group",
        "",
        *_counts_table(report.by_rule_group, with_description=False),
    ]


def _counts_table(items: Sequence[LabelledCount], *, with_description: bool) -> list[str]:
    if with_description:
        rows = ["| Rule | Description | Total | Attack | Benign |", "|---|---|---:|---:|---:|"]
        rows += [
            f"| {i.key} | {_escape(i.description)} | {i.total:,} | {i.attack:,} | {i.benign:,} |"
            for i in items
        ]
        return rows
    rows = ["| Key | Total | Attack | Benign |", "|---|---:|---:|---:|"]
    rows += [f"| {i.key} | {i.total:,} | {i.attack:,} | {i.benign:,} |" for i in items]
    return rows


def _escape(text: str) -> str:
    return text.replace("|", "\\|")
