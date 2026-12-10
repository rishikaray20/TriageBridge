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
