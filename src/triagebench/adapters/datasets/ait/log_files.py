"""Enumerates and reads the ingestible log files of an unpacked AIT-LDSv2 scenario."""

from __future__ import annotations

from collections.abc import Iterator
from fnmatch import fnmatchcase
from pathlib import Path

from triagebench.adapters.datasets.ait.config import AitConfig
from triagebench.adapters.datasets.ait.layout import AitLayout
from triagebench.domain.entities import Host
from triagebench.domain.errors import NotFoundError
from triagebench.domain.scenario import Scenario
from triagebench.ports.telemetry import LogFile

_GATHER = "gather"
_LOGS = "logs"


class AitLogFileSource:
    """`LogFileSource` over `gather/<host>/logs/**` (ADR 0009).

    Only hosts present in the scenario inventory are read, so attacker hosts (dropped by the
    catalogue) are never ingested. `labels/`, `processing/`, `rules/` and `environment/` are
    never touched. Excluded globs are matched against the path below `logs/`.
    """

    def __init__(self, config: AitConfig, layout: AitLayout) -> None:
        """Wire the dataset configuration and on-disk layout."""
        self._config = config
        self._layout = layout

    def list_log_files(self, scenario: Scenario) -> Iterator[LogFile]:
        """Yield every ingestible log file, ordered by host and path."""
        gather = self._layout.scenario_root(scenario.name) / _GATHER
        if not gather.is_dir():
            msg = f"scenario {scenario.name} is not unpacked; run `tb data download` first"
            raise NotFoundError(msg)
        for host in sorted(scenario.hosts, key=lambda item: item.name):
            if host.name in self._config.excluded_hosts:
                continue
            yield from self._files_of(gather, host)

    def read_lines(self, scenario: Scenario, log_file: LogFile) -> Iterator[tuple[int, str]]:
        """Yield `(line number, text)`, splitting on LF only; undecodable bytes are replaced."""
        path = self._layout.scenario_root(scenario.name) / log_file.relative_path
        with path.open(encoding="utf-8", errors="replace", newline="\n") as handle:
            for number, line in enumerate(handle, start=1):
                yield number, line.rstrip("\r\n")

    def _files_of(self, gather: Path, host: Host) -> Iterator[LogFile]:
        logs_dir = gather / host.name / _LOGS
        if not logs_dir.is_dir():
            return
        scenario_root = gather.parent
        for path in sorted(p for p in logs_dir.rglob("*") if p.is_file()):
            below_logs = path.relative_to(logs_dir).as_posix()
            if self._excluded(below_logs):
                continue
            yield LogFile(
                relative_path=path.relative_to(scenario_root).as_posix(),
                host=host,
                dataset_name=self._config.log_dataset.name,
                dataset_version=self._config.log_dataset.version,
            )

    def _excluded(self, below_logs: str) -> bool:
        return any(fnmatchcase(below_logs, glob) for glob in self._config.excluded_log_globs)
