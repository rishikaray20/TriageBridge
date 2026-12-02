"""In-memory implementations of the ports, for application tests and contract suites."""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, field

from triagebench.domain.alert import Alert
from triagebench.domain.dataset import DatasetArtifact
from triagebench.domain.ground_truth import GroundTruthLabel
from triagebench.domain.report import DataReport
from triagebench.domain.scenario import Scenario
from triagebench.domain.splits import SplitManifest
from triagebench.domain.telemetry import TelemetryEvent
from triagebench.ports.datasets import FetchReport
from triagebench.ports.reporting import SplitConfig
from triagebench.ports.system import ServiceHealth, ToolStatus
from triagebench.ports.telemetry import LogFile, WriteStats


class InMemoryAlertSource:
    """`AlertSource` over a list of alerts."""

    def __init__(self, alerts: Sequence[Alert]) -> None:
        """Serve `alerts` for any scenario whose name matches their scenario id."""
        self._alerts = list(alerts)

    def iter_alerts(self, scenario: Scenario) -> Iterator[Alert]:
        """Yield alerts of the scenario in insertion order."""
        yield from (a for a in self._alerts if a.scenario_id == scenario.name)


class InMemoryAlertWriter:
    """`AlertWriter` keyed by alert id."""

    def __init__(self) -> None:
        """Start empty."""
        self.alerts: dict[str, Alert] = {}

    def write_alerts(self, scenario: Scenario, alerts: Iterable[Alert]) -> int:  # noqa: ARG002
        """Store alerts by id."""
        count = 0
        for alert in alerts:
            self.alerts[alert.id] = alert
            count += 1
        return count


class InMemoryTelemetryWriter:
    """`TelemetryWriter` keyed by event id."""

    def __init__(self) -> None:
        """Start empty."""
        self.events: dict[str, TelemetryEvent] = {}
        self.prepared: list[str] = []
        self.finalized: list[str] = []

    def prepare(self, scenario: Scenario) -> None:
        """Record the call."""
        self.prepared.append(scenario.name)

    def write_events(self, scenario: Scenario, events: Iterable[TelemetryEvent]) -> WriteStats:  # noqa: ARG002
        """Store events by id."""
        count = 0
        for event in events:
            self.events[event.event_id] = event
            count += 1
        return WriteStats(written=count)

    def finalize(self, scenario: Scenario) -> None:
        """Record the call."""
        self.finalized.append(scenario.name)


class InMemoryLogFileSource:
    """`LogFileSource` over in-memory files."""

    def __init__(self, files: dict[LogFile, list[str]]) -> None:
        """Serve the given files and their lines."""
        self._files = files

    def list_log_files(self, scenario: Scenario) -> Iterator[LogFile]:  # noqa: ARG002
        """Yield files sorted by path."""
        yield from sorted(self._files, key=lambda item: item.relative_path)

    def read_lines(self, scenario: Scenario, log_file: LogFile) -> Iterator[tuple[int, str]]:  # noqa: ARG002
        """Yield numbered lines."""
        yield from enumerate(self._files[log_file], start=1)


class InMemoryCheckpointStore:
    """`CheckpointStore` backed by a dict of sets."""

    def __init__(self) -> None:
        """Start empty."""
        self.done: dict[str, set[str]] = {}

    def is_done(self, namespace: str, key: str) -> bool:
        """True if marked."""
        return key in self.done.get(namespace, set())

    def mark_done(self, namespace: str, key: str) -> None:
        """Mark a key."""
        self.done.setdefault(namespace, set()).add(key)

    def reset(self, namespace: str) -> None:
        """Forget a namespace."""
        self.done.pop(namespace, None)


@dataclass
class RecordingProgress:
    """`ProgressSink` that records updates."""

    updates: list[tuple[str, int, int | None]] = field(default_factory=list)

    def update(self, task: str, done: int, total: int | None = None) -> None:
        """Record one update."""
        self.updates.append((task, done, total))


class InMemoryGroundTruthRepository:
    """`GroundTruthRepository` keyed by (method, alert id)."""

    def __init__(self) -> None:
        """Start empty."""
        self.rows: dict[tuple[str, str], GroundTruthLabel] = {}

    def save_labels(self, labels: Iterable[GroundTruthLabel]) -> int:
        """Insert or replace."""
        count = 0
        for label in labels:
            self.rows[(label.labelling_method_version, label.alert_id)] = label
            count += 1
        return count

    def get_label(self, method_version: str, alert_id: str) -> GroundTruthLabel | None:
        """Look up one label."""
        return self.rows.get((method_version, alert_id))

    def iter_labels(self, method_version: str, scenario_id: str) -> Iterator[GroundTruthLabel]:
        """Yield labels ordered by alert id."""
        matching = [
            label
            for (method, _), label in self.rows.items()
            if method == method_version and label.scenario_id == scenario_id
        ]
        yield from sorted(matching, key=lambda label: label.alert_id)

    def delete_labels(self, method_version: str, scenario_id: str) -> int:
        """Delete matching labels."""
        doomed = [
            key
            for key, label in self.rows.items()
            if key[0] == method_version and label.scenario_id == scenario_id
        ]
        for key in doomed:
            del self.rows[key]
        return len(doomed)


class FixedLabelProvider:
    """`LabelProvider` that labels alerts whose id is in `attack_ids` as attacks."""

    def __init__(self, method: str, attack_ids: set[str], *, drop: int = 0) -> None:
        """Configure the method name, attack ids and how many labels to drop (for errors)."""
        self._method = method
        self._attack_ids = attack_ids
        self._drop = drop

    @property
    def method_version(self) -> str:
        """The method id."""
        return self._method

    def labels_for(self, scenario: Scenario, alerts: Sequence[Alert]) -> Iterator[GroundTruthLabel]:
        """Label each alert (minus `drop` at the end)."""
        for alert in alerts[: len(alerts) - self._drop]:
            attack = alert.id in self._attack_ids
            yield GroundTruthLabel(
                alert_id=alert.id,
                scenario_id=scenario.name,
                is_attack=attack,
                label_source="fixed",
                labelling_method_version=self._method,
                attack_step="scan" if attack else None,
            )


class FakeDatasetProvider:
    """`DatasetProvider` with configurable artifacts and missing bytes."""

    def __init__(
        self, artifacts: dict[str, list[DatasetArtifact]], missing: dict[str, int]
    ) -> None:
        """Map scenario -> artifacts and artifact name -> missing bytes."""
        self._artifacts = artifacts
        self._missing = missing
        self.fetched: list[str] = []

    def artifacts_for(self, scenario_name: str) -> Sequence[DatasetArtifact]:
        """Artifacts of a scenario."""
        return self._artifacts[scenario_name]

    def missing_bytes(self, artifact: DatasetArtifact) -> int:
        """Configured missing bytes."""
        return self._missing.get(artifact.name, 0)

    def fetch(self, scenario_name: str) -> Sequence[FetchReport]:
        """Record and report every artifact as fetched."""
        self.fetched.append(scenario_name)
        return [
            FetchReport(a, self._missing.get(a.name, 0), verified=True, skipped=False)
            for a in self._artifacts[scenario_name]
        ]


class FakeLabController:
    """`LabController` that records calls and returns preset health."""

    def __init__(self, health: tuple[ServiceHealth, ...]) -> None:
        """Preset the health returned by `status`."""
        self.health = health
        self.calls: list[str] = []

    def up(self, *, with_dashboards: bool) -> None:
        """Record the call."""
        self.calls.append(f"up:{with_dashboards}")

    def down(self) -> None:
        """Record the call."""
        self.calls.append("down")

    def status(self) -> tuple[ServiceHealth, ...]:
        """Return preset health."""
        return self.health


@dataclass(frozen=True)
class FakeProbe:
    """`ToolProbe` returning a fixed status."""

    status: ToolStatus

    def probe(self) -> ToolStatus:
        """Return the fixed status."""
        return self.status


class InMemorySplitStore:
    """`SplitStore` in memory."""

    def __init__(self, config: SplitConfig) -> None:
        """Start with a config and no manifest."""
        self.config = config
        self.manifest: SplitManifest | None = None
        self.lock: str | None = None

    def load_config(self) -> SplitConfig:
        """Return the config."""
        return self.config

    def save_manifest(self, manifest: SplitManifest) -> None:
        """Store manifest and hash."""
        self.manifest = manifest
        self.lock = manifest.content_hash()

    def load_manifest(self) -> SplitManifest | None:
        """Return the manifest."""
        return self.manifest

    def load_locked_hash(self) -> str | None:
        """Return the lock."""
        return self.lock


class RecordingReportWriter:
    """`DataReportWriter` that keeps the last report."""

    def __init__(self) -> None:
        """Start empty."""
        self.reports: list[DataReport] = []

    def write(self, report: DataReport) -> str:
        """Keep the report."""
        self.reports.append(report)
        return "memory://report"
