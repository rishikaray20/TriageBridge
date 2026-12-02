"""Checks on the real, downloaded AIT data (skipped when it is absent; run with `-m slow`).

The expected numbers were established in docs/notes/dataset_formats.md and docs/labelling.md.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import pytest

from triagebench.adapters.datasets.ait.alerts import AitAminerAlertSource, AitWazuhAlertSource
from triagebench.adapters.datasets.ait.catalog import AitScenarioCatalog
from triagebench.adapters.datasets.ait.config import AitConfig, load_ait_config
from triagebench.adapters.datasets.ait.layout import AitLayout
from triagebench.adapters.datasets.ait.log_files import AitLogFileSource
from triagebench.adapters.datasets.ait.parsers import ait_parser_table
from triagebench.adapters.ground_truth.ait_labels import AitEventLabelProvider, AitTimeLabelProvider
from triagebench.application.ingestion import host_log_path
from triagebench.application.parsing import ParserRegistry
from triagebench.domain.alert import Alert
from triagebench.domain.scenario import Scenario

pytestmark = pytest.mark.slow

SCENARIO = "russellmitchell"
LAYOUT = AitLayout(Path("data/raw"))


@pytest.fixture(scope="module")
def config() -> AitConfig:
    if (
        not LAYOUT.servers_inventory(SCENARIO).exists()
        or not LAYOUT.wazuh_alerts(SCENARIO).exists()
    ):
        pytest.skip(f"{SCENARIO} not downloaded")
    return load_ait_config(Path("config/datasets/ait.yaml"))


@pytest.fixture(scope="module")
def lab(config: AitConfig) -> Scenario:
    return AitScenarioCatalog(config, LAYOUT).get(SCENARIO)


@pytest.fixture(scope="module")
def alerts(config: AitConfig, lab: Scenario) -> list[Alert]:
    wazuh = AitWazuhAlertSource(config, LAYOUT).iter_alerts(lab)
    aminer = AitAminerAlertSource(config, LAYOUT).iter_alerts(lab)
    return [*wazuh, *aminer]


def test_alert_counts_and_hosts(alerts: list[Alert], lab: Scenario) -> None:
    by_file = Counter(alert.provenance.file for alert in alerts)
    assert by_file == {f"{SCENARIO}_wazuh.json": 41488, f"{SCENARIO}_aminer.json": 4056}
    assert len({alert.id for alert in alerts}) == len(alerts)
    assert not [a for a in alerts if a.host.name.startswith("unresolved-")]
    assert all(lab.window.contains(a.timestamp) for a in alerts)


def test_event_labels(alerts: list[Alert], lab: Scenario) -> None:
    provider = AitEventLabelProvider(
        LAYOUT.ads_dir / "alerts_csv.zip", LAYOUT.ads_extracted_dir, "authors", 0
    )
    labels = list(provider.labels_for(lab, alerts))
    assert Counter(label.is_attack for label in labels) == {True: 10962, False: 34582}


def test_time_labels_agree_mostly(alerts: list[Alert], lab: Scenario) -> None:
    provider = AitTimeLabelProvider(LAYOUT.ads_dir / "labels.csv", "phases")
    attack = sum(label.is_attack for label in provider.labels_for(lab, alerts))
    assert attack == 10958 + 1057


def test_every_log_file_has_a_parser(config: AitConfig, lab: Scenario) -> None:
    registry = ParserRegistry()
    for pattern, parser in ait_parser_table():
        registry.register(pattern, parser)
    files = list(AitLogFileSource(config, LAYOUT).list_log_files(lab))
    assert files
    assert [
        f.relative_path for f in files if registry.resolve(host_log_path(f.relative_path)) is None
    ] == []
    assert not [f for f in files if "attacker" in f.relative_path]
