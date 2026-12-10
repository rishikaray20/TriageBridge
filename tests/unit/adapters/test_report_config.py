"""config/reports.yaml loading (ADR 0026)."""

from __future__ import annotations

from pathlib import Path

import pytest

from triagebench.adapters.config.experiments import load_experiment
from triagebench.adapters.config.reports import load_report_defaults
from triagebench.domain.errors import ConfigurationError, NotFoundError
from triagebench.ports.reporting import ReportDefaults

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[3]


def test_repository_file_names_existing_experiments() -> None:
    defaults = load_report_defaults(ROOT / "config" / "reports.yaml")
    names = {load_experiment(p).name for p in (ROOT / "experiments").glob("*.yaml")}
    assert set(defaults) <= names
    assert defaults["e4_classical"] == ReportDefaults(reference="escalate_all")
    assert defaults["e0_dev_timing"].resamples == 2000


def test_confirmatory_comparisons_match_the_preregistration() -> None:
    t1 = load_report_defaults(ROOT / "config" / "reports.yaml")["t1_confirmatory"]
    confirmatory = [(a, b) for a, b, family in t1.comparisons if family == "confirmatory"]
    assert confirmatory == [
        ("evidence_sufficient", "react"),
        ("evidence_sufficient", "self_refine"),
        ("evidence_sufficient", "cove"),
        ("evidence_sufficient", "self_consistency"),
        ("evidence_sufficient-qwen3", "react-qwen3"),
    ]
    h3 = [(a, b) for a, b, family in t1.comparisons if family == "h3"]
    assert h3 == [("evidence_sufficient_challenger", "evidence_sufficient")]
    labels = {
        c.label for c in load_experiment(ROOT / "experiments" / "t1_confirmatory.yaml").configs
    }
    assert {label for a, b, _ in t1.comparisons for label in (a, b)} <= labels


def test_missing_entries_use_defaults(tmp_path: Path) -> None:
    path = tmp_path / "r.yaml"
    path.write_text("version: 1\nexperiments:\n  x: {}\n", encoding="utf-8")
    assert load_report_defaults(path) == {"x": ReportDefaults()}


@pytest.mark.parametrize(
    "text",
    [
        "experiments: {}\n",
        "version: 1\nexperiments:\n  x: {resamples: 5}\n",
        "version: 1\nexperiments:\n  x: {colour: red}\n",
        "version: 1\nexperiments:\n  x: {comparisons: [{a: p, b: q}]}\n",
    ],
)
def test_malformed_files_are_refused(tmp_path: Path, text: str) -> None:
    path = tmp_path / "r.yaml"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(ConfigurationError, match="invalid reports file"):
        load_report_defaults(path)


def test_missing_file(tmp_path: Path) -> None:
    with pytest.raises(NotFoundError):
        load_report_defaults(tmp_path / "none.yaml")
