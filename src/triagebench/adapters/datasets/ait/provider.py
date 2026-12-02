"""Download, verify and unpack AIT artifacts from Zenodo and GitHub (resumable)."""

from __future__ import annotations

import hashlib
import zipfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import httpx
import structlog

from triagebench.adapters.datasets.ait.config import AitConfig
from triagebench.adapters.datasets.ait.layout import AitLayout
from triagebench.domain.dataset import DatasetArtifact
from triagebench.domain.errors import ExternalServiceError, IntegrityError
from triagebench.ports.datasets import FetchReport
from triagebench.ports.system import ProgressSink

_CHUNK = 1024 * 1024
_HTTP_OK = 200
_HTTP_PARTIAL = 206

log = structlog.get_logger(component="ait-provider")


@dataclass(frozen=True, slots=True)
class _Target:
    """One artifact, where it is stored, and (optionally) what to unpack where."""

    artifact: DatasetArtifact
    path: Path
    unpack_to: Path | None = None
    members: tuple[str, ...] | None = None
    marker_key: str = ""


def md5_of(path: Path) -> str:
    """Return the MD5 hex digest of a file (the datasets publish MD5 checksums)."""
    digest = hashlib.md5(usedforsecurity=False)
    with path.open("rb") as handle:
        while chunk := handle.read(_CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


class AitDatasetProvider:
    """`DatasetProvider` for the shared AIT-ADS artifacts and one AIT-LDSv2 archive per scenario."""

    def __init__(
        self,
        config: AitConfig,
        layout: AitLayout,
        client: httpx.Client,
        progress: ProgressSink,
    ) -> None:
        """Wire configuration, on-disk layout, an HTTP client and a progress sink."""
        self._config = config
        self._layout = layout
        self._client = client
        self._progress = progress
        self._archive_names = {cfg.archive.name for cfg in config.scenarios.values()}

    def artifacts_for(self, scenario_name: str) -> Sequence[DatasetArtifact]:
        """Return the shared artifacts plus the scenario's archive."""
        return tuple(target.artifact for target in self._targets(scenario_name))

    def missing_bytes(self, artifact: DatasetArtifact) -> int:
        """Bytes of `artifact` not yet on disk."""
        path = self._path_of(artifact)
        have = path.stat().st_size if path.exists() else 0
        return max(artifact.size_bytes - have, 0)

    def fetch(self, scenario_name: str) -> Sequence[FetchReport]:
        """Download (resuming partial files), verify MD5 and unpack each artifact."""
        return [self._fetch_one(target) for target in self._targets(scenario_name)]

    def _targets(self, scenario_name: str) -> tuple[_Target, ...]:
        shared = self._config.shared_artifacts
        template = self._config.archive_url_template
        ads = shared.ait_ads.to_domain(template)
        archive = self._config.scenario(scenario_name).archive.to_domain(template)
        phase_labels = shared.ait_ads_phase_labels.to_domain(template)
        alert_labels = shared.ait_ads_alert_labels.to_domain(template)
        return (
            _Target(
                ads,
                self._path_of(ads),
                unpack_to=self._layout.ads_extracted_dir,
                members=(f"{scenario_name}_wazuh.json", f"{scenario_name}_aminer.json"),
                marker_key=f"{ads.name}-{scenario_name}",
            ),
            _Target(phase_labels, self._path_of(phase_labels)),
            _Target(alert_labels, self._path_of(alert_labels)),
            _Target(
                archive,
                self._path_of(archive),
                unpack_to=self._layout.scenario_root(scenario_name),
                marker_key=archive.name,
            ),
        )

    def _path_of(self, artifact: DatasetArtifact) -> Path:
        if artifact.name in self._archive_names:
            return self._layout.lds_dir / artifact.name
        return self._layout.ads_dir / artifact.name

    def _fetch_one(self, target: _Target) -> FetchReport:
        artifact = target.artifact
        downloaded = self._download(artifact, target.path)
        if md5_of(target.path) != artifact.md5:
            target.path.unlink()
            msg = f"MD5 mismatch for {artifact.name}; the file was deleted, please retry"
            raise IntegrityError(msg)
        if target.unpack_to is not None:
            self._unpack(target, target.unpack_to)
        log.info("artifact.ready", artifact=artifact.name, downloaded_bytes=downloaded)
        return FetchReport(artifact, downloaded, verified=True, skipped=downloaded == 0)

    def _download(self, artifact: DatasetArtifact, path: Path) -> int:
        path.parent.mkdir(parents=True, exist_ok=True)
        have = path.stat().st_size if path.exists() else 0
        if have == artifact.size_bytes:
            return 0
        if have > artifact.size_bytes:
            path.unlink()
            have = 0
        headers = {"Range": f"bytes={have}-"} if have else {}
        try:
            with self._client.stream("GET", artifact.url, headers=headers) as response:
                return self._write_stream(response, artifact, path, have)
        except httpx.HTTPError as exc:
            msg = f"download of {artifact.name} failed: {exc}"
            raise ExternalServiceError(msg) from exc

    def _write_stream(
        self, response: httpx.Response, artifact: DatasetArtifact, path: Path, have: int
    ) -> int:
        if response.status_code not in {_HTTP_OK, _HTTP_PARTIAL}:
            msg = f"download of {artifact.name} returned HTTP {response.status_code}"
            raise ExternalServiceError(msg)
        resumed = response.status_code == _HTTP_PARTIAL
        offset = have if resumed else 0
        written = offset
        with path.open("ab" if resumed else "wb") as handle:
            for chunk in response.iter_bytes(_CHUNK):
                handle.write(chunk)
                written += len(chunk)
                self._progress.update(f"download {artifact.name}", written, artifact.size_bytes)
        return written - offset

    def _unpack(self, target: _Target, destination: Path) -> None:
        marker = self._layout.unpacked_marker(target.marker_key)
        if marker.exists() and marker.read_text(encoding="utf-8") == target.artifact.md5:
            return
        destination.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(target.path) as archive:
            _check_member_paths(archive, destination)
            archive.extractall(destination, members=target.members)
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(target.artifact.md5, encoding="utf-8")


def _check_member_paths(archive: zipfile.ZipFile, destination: Path) -> None:
    """Refuse archives whose members would escape the destination (zip slip)."""
    root = destination.resolve()
    for name in archive.namelist():
        resolved = (root / name).resolve()
        if resolved != root and root not in resolved.parents:
            msg = f"archive member escapes destination: {name}"
            raise IntegrityError(msg)
