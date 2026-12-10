"""AIT label providers (ADR 0006, docs/labelling.md).

* `AitEventLabelProvider` (`ait-event-v1`, primary): the dataset authors' per-alert
  `event_label`, from `alerts_csv/<scenario>_alerts.txt` in their published `alerts_csv.zip`.
  Rows are in alert-file order: every line of `<scenario>_wazuh.json` except those containing
  "The average number" (the authors' `analyze.py` skips them), then every line of
  `<scenario>_aminer.json`. Each alert is joined to its row by provenance (file, line) and the
  row is verified against the alert's description and agent IP (and time, within a
  tolerance). Any mismatch raises `IntegrityError`.
* `AitTimeLabelProvider` (`ait-time-v1`, secondary): attack if the alert time falls in an
  attack-phase window `[start, end)` from AIT-ADS `labels.csv`.
"""

from __future__ import annotations

import csv
import io
import zipfile
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from triagebench.domain.alert import Alert, SourceSystem
from triagebench.domain.errors import IntegrityError, NotFoundError
from triagebench.domain.ground_truth import GroundTruthLabel
from triagebench.domain.scenario import Scenario
from triagebench.domain.time import TimeWindow, from_epoch

EVENT_METHOD = "ait-event-v1"
TIME_METHOD = "ait-time-v1"
_BENIGN_EVENT = "-"
_SKIPPED_MARKER = "The average number"
_WAZUH_PREFIX = "Wazuh: "
_SURICATA_PREFIX = "Suricata: "


@dataclass(frozen=True, slots=True)
class _Row:
    time: int
    name: str
    ip: str
    event_label: str


def _wazuh_file(scenario: str) -> str:
    return f"{scenario}_wazuh.json"


def _aminer_file(scenario: str) -> str:
    return f"{scenario}_aminer.json"


class AitEventLabelProvider:
    """`LabelProvider` for the authors' event-based labels."""

    def __init__(
        self, labels_zip: Path, alerts_dir: Path, source_note: str, time_tolerance_seconds: int
    ) -> None:
        """Wire the label archive, the unpacked alert files and the time tolerance."""
        self._labels_zip = labels_zip
        self._alerts_dir = alerts_dir
        self._source_note = source_note
        self._tolerance = time_tolerance_seconds

    @property
    def method_version(self) -> str:
        """The labelling method id."""
        return EVENT_METHOD

    def labels_for(self, scenario: Scenario, alerts: Sequence[Alert]) -> Iterator[GroundTruthLabel]:
        """Yield one verified label per alert."""
        rows = self._rows(scenario.name)
        row_index = self._row_index(scenario.name)
        for alert in alerts:
            key = (alert.provenance.file, alert.provenance.line_number)
            if key not in row_index:
                msg = f"{EVENT_METHOD}: no label row for {key}"
                raise IntegrityError(msg)
            row = rows[row_index[key]]
            self._verify(alert, row)
            is_attack = row.event_label != _BENIGN_EVENT
            yield GroundTruthLabel(
                alert_id=alert.id,
                scenario_id=scenario.name,
                is_attack=is_attack,
                label_source=self._source_note,
                labelling_method_version=EVENT_METHOD,
                attack_step=row.event_label if is_attack else None,
            )

    def _rows(self, scenario: str) -> list[_Row]:
        if not self._labels_zip.exists():
            msg = f"{self._labels_zip} missing; run `tb data download` first"
            raise NotFoundError(msg)
        member = f"alerts_csv/{scenario}_alerts.txt"
        with zipfile.ZipFile(self._labels_zip) as archive, archive.open(member) as handle:
            reader = csv.DictReader(io.TextIOWrapper(handle, encoding="utf-8"))
            return [
                _Row(int(row["time"]), row["name"], row["ip"], row["event_label"]) for row in reader
            ]

    def _row_index(self, scenario: str) -> dict[tuple[str, int], int]:
        index: dict[tuple[str, int], int] = {}
        for file_name, skip_marker in (
            (_wazuh_file(scenario), True),
            (_aminer_file(scenario), False),
        ):
            path = self._alerts_dir / file_name
            for number in _alert_line_numbers(path, skip_marker=skip_marker):
                index[(file_name, number)] = len(index)
        return index

    def _verify(self, alert: Alert, row: _Row) -> None:
        expected_name = alert.rule_description
        if alert.source_system is not SourceSystem.AMINER and not expected_name.startswith(
            _SURICATA_PREFIX
        ):
            expected_name = _WAZUH_PREFIX + expected_name
        address = alert.host.ip.value if alert.host.ip else ""
        drift = abs(int(alert.timestamp.timestamp()) - row.time)
        if row.name != expected_name or row.ip != address or drift > self._tolerance:
            msg = (
                f"{EVENT_METHOD}: row does not match alert {alert.id} "
                f"({row.name!r} vs {expected_name!r}, {row.ip} vs {address}, drift {drift}s)"
            )
            raise IntegrityError(msg)


class AitTimeLabelProvider:
    """`LabelProvider` for attack-phase time windows from AIT-ADS `labels.csv`."""

    def __init__(self, phases_csv: Path, source_note: str) -> None:
        """Wire the phase file."""
        self._phases_csv = phases_csv
        self._source_note = source_note

    @property
    def method_version(self) -> str:
        """The labelling method id."""
        return TIME_METHOD

    def labels_for(self, scenario: Scenario, alerts: Sequence[Alert]) -> Iterator[GroundTruthLabel]:
        """Yield one label per alert from the phase windows."""
        phases = self._phases(scenario.name)
        for alert in alerts:
            phase = next(
                (name for name, window in phases.items() if window.contains(alert.timestamp)), None
            )
            yield GroundTruthLabel(
                alert_id=alert.id,
                scenario_id=scenario.name,
                is_attack=phase is not None,
                label_source=self._source_note,
                labelling_method_version=TIME_METHOD,
                attack_step=phase,
            )

    def _phases(self, scenario: str) -> Mapping[str, TimeWindow]:
        if not self._phases_csv.exists():
            msg = f"{self._phases_csv} missing; run `tb data download` first"
            raise NotFoundError(msg)
        with self._phases_csv.open(encoding="utf-8", newline="") as handle:
            phases = {
                row["attack"]: TimeWindow(
                    from_epoch(float(row["start"])), from_epoch(float(row["end"]))
                )
                for row in csv.DictReader(handle)
                if row["scenario"] == scenario
            }
        if not phases:
            msg = f"no attack phases for {scenario} in {self._phases_csv}"
            raise IntegrityError(msg)
        return phases


def _alert_line_numbers(path: Path, *, skip_marker: bool) -> Iterator[int]:
    """1-based numbers of the alert lines of one file (blank and skipped lines left out).

    Raises:
        NotFoundError: If the file is missing.
    """
    if not path.exists():
        msg = f"{path} missing; run `tb data download` first"
        raise NotFoundError(msg)
    with path.open(encoding="utf-8") as handle:
        for number, line in enumerate(handle, start=1):
            if line.strip() and not (skip_marker and _SKIPPED_MARKER in line):
                yield number
