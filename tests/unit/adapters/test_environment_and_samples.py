"""ProcessEnvironmentProbe (temporary git repository) and the frozen alert sets."""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from collections.abc import Mapping, Sequence
from pathlib import Path

import pytest

from tests.builders import T0
from triagebench.adapters.environment.probe import (
    ProbeSources,
    ProcessEnvironmentProbe,
    sha256_file,
)
from triagebench.adapters.samples.frozen import FrozenAlertSets
from triagebench.application.runs import sample_order
from triagebench.domain.errors import (
    ConfigurationError,
    ExternalServiceError,
    IntegrityError,
    NotFoundError,
)
from triagebench.domain.experiment import AlertSet, canonical_hash
from triagebench.domain.splits import SplitManifest

pytestmark = pytest.mark.unit

GIT = shutil.which("git")
needs_git = pytest.mark.skipif(GIT is None, reason="git is not installed")


def _git(repo: Path, *args: str) -> None:
    assert GIT is not None
    identity = [
        "-c",
        "user.name=t",
        "-c",
        "user.email=t@example.invalid",
        "-c",
        "commit.gpgsign=false",
    ]
    command = [GIT, "-C", str(repo), *identity, *args]
    subprocess.run(command, check=True, capture_output=True)  # noqa: S603 - test git calls


def _digests(models: Sequence[str]) -> Mapping[str, str]:
    return {model: f"sha256:{model}" for model in models if model != "none"}


def _repo(tmp_path: Path) -> ProbeSources:
    repo = tmp_path / "repo"
    (repo / "prompts" / "react").mkdir(parents=True)
    (repo / "prompts" / "react" / "system.v1.j2").write_text("v1", encoding="utf-8")
    (repo / "prompts" / "react" / "system.v2.j2").write_text("v2", encoding="utf-8")
    (repo / "config").mkdir()
    (repo / "config" / "strategies.yaml").write_text("version: 1\n", encoding="utf-8")
    (repo / "uv.lock").write_bytes(b"lock\r\n")  # hashes like LF (eol normalisation)
    (repo / "ENVIRONMENT.md").write_text("# Machine\n", encoding="utf-8")
    _git(repo, "init", "-q")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "init")
    return ProbeSources(
        repo_root=repo,
        prompts_dir=repo / "prompts",
        config_paths=(repo / "config" / "strategies.yaml",),
        environment_doc=repo / "ENVIRONMENT.md",
    )


def _probe(sources: ProbeSources) -> ProcessEnvironmentProbe:
    return ProcessEnvironmentProbe(sources, _digests, lambda: "s" * 64, lambda: T0)


@needs_git
def test_capture_from_a_clean_then_dirty_repository(tmp_path: Path) -> None:
    sources = _repo(tmp_path)
    capture = _probe(sources).capture(["m1", "none"])
    assert len(capture.git_sha) == 40
    assert not capture.git_dirty
    assert capture.uv_lock_sha256 == hashlib.sha256(b"lock\n").hexdigest()
    assert dict(capture.prompt_templates) == {
        "react/system@v1": hashlib.sha256(b"v1").hexdigest(),
        "react/system@v2": hashlib.sha256(b"v2").hexdigest(),
    }
    assert dict(capture.config_hashes) == {
        "strategies.yaml": hashlib.sha256(b"version: 1\n").hexdigest()
    }
    assert dict(capture.model_digests) == {"m1": "sha256:m1"}
    assert (capture.split_hash, capture.captured_at) == ("s" * 64, T0)
    assert capture.python
    assert capture.hardware.endswith("# Machine\n")
    (sources.repo_root / "uv.lock").write_text("changed\n", encoding="utf-8")
    changed = _probe(sources).capture(["m1"])
    assert changed.git_dirty
    assert changed.reproducibility_key() != capture.reproducibility_key()


def test_extra_hashes_join_the_config_hashes(tmp_path: Path) -> None:
    config = tmp_path / "strategies.yaml"
    config.write_text("version: 1\n", encoding="utf-8")
    probe = ProcessEnvironmentProbe(
        ProbeSources(tmp_path, tmp_path, (config,)),
        _digests,
        lambda: "s" * 64,
        extra_hashes=lambda: {"toolset": "t" * 64},
    )
    hashes = probe._config_hashes()
    assert hashes["toolset"] == "t" * 64
    assert set(hashes) == {"strategies.yaml", "toolset"}


@needs_git
def test_probe_errors(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    sources = _repo(tmp_path)
    twice = ProbeSources(
        sources.repo_root, sources.prompts_dir, (*sources.config_paths, *sources.config_paths)
    )
    with pytest.raises(ConfigurationError, match="named"):
        _probe(twice).capture([])
    missing = ProbeSources(sources.repo_root, sources.prompts_dir, (tmp_path / "absent.yaml",))
    with pytest.raises(NotFoundError):
        _probe(missing).capture([])
    not_a_repo = tmp_path / "plain"
    not_a_repo.mkdir()
    with pytest.raises(ExternalServiceError, match="git rev-parse"):
        _probe(ProbeSources(not_a_repo, sources.prompts_dir, ())).capture([])
    monkeypatch.setattr(shutil, "which", lambda _: None)
    with pytest.raises(ExternalServiceError, match="not installed"):
        _probe(sources).capture([])


def test_hardware_without_environment_doc_and_hash_errors(tmp_path: Path) -> None:
    probe = ProcessEnvironmentProbe(
        ProbeSources(tmp_path, tmp_path, ()), _digests, lambda: "s" * 64
    )
    assert "cpus=" in probe._hardware()
    with pytest.raises(ExternalServiceError):
        sha256_file(tmp_path)  # a directory cannot be read as a file
    unreadable = ProcessEnvironmentProbe(
        ProbeSources(tmp_path, tmp_path, (), environment_doc=tmp_path / "doc"),
        _digests,
        lambda: "s" * 64,
    )
    (tmp_path / "doc").mkdir()
    assert "cpus=" in unreadable._hardware()


MANIFEST = SplitManifest(
    dev_scenarios=("devlab",),
    test_scenarios=("heldout",),
    dev_sample_scenario="devlab",
    dev_sample_alert_ids=tuple(f"s-{i:02d}" for i in range(6)),
    label_method="m-v1",
    seed=7,
)


class StubGuard:
    def verify(self) -> SplitManifest:
        return MANIFEST


def test_dev_sample_reuses_the_shared_run_order(tmp_path: Path) -> None:
    sets = FrozenAlertSets(StubGuard(), tmp_path / "test_sample.json")
    pairs = sets.alert_ids(AlertSet.DEV_SAMPLE)
    assert pairs == tuple(("devlab", a) for a in sample_order(MANIFEST, 6))
    assert sets.content_hash(AlertSet.DEV_SAMPLE) == canonical_hash([list(p) for p in pairs])


def test_test_sample_file(tmp_path: Path) -> None:
    path = tmp_path / "test_sample.json"
    sets = FrozenAlertSets(StubGuard(), path)
    with pytest.raises(NotFoundError, match="not been built"):
        sets.alert_ids(AlertSet.TEST_SAMPLE)
    body = {
        "name": "test_sample_v1",
        "seed": 1,
        "method": "stratified",
        "alerts": [
            {"scenario": "heldout", "alert_id": "t-2"},
            {"scenario": "heldout", "alert_id": "t-1"},
        ],
    }
    path.write_text(json.dumps(body), encoding="utf-8")
    assert sets.alert_ids(AlertSet.TEST_SAMPLE) == (("heldout", "t-2"), ("heldout", "t-1"))


@pytest.mark.parametrize(
    "content",
    [
        "{not json",
        json.dumps({"alerts": "x"}),
        json.dumps({"alerts": ["x"]}),
        json.dumps({"alerts": [{"scenario": "s"}]}),
        json.dumps({"alerts": []}),
        json.dumps({"alerts": [{"scenario": "s", "alert_id": "a"}] * 2}),
    ],
)
def test_malformed_test_samples_are_integrity_errors(tmp_path: Path, content: str) -> None:
    path = tmp_path / "test_sample.json"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(IntegrityError):
        FrozenAlertSets(StubGuard(), path).alert_ids(AlertSet.TEST_SAMPLE)


def test_unreadable_test_sample(tmp_path: Path) -> None:
    with pytest.raises(ExternalServiceError):
        FrozenAlertSets(StubGuard(), tmp_path).alert_ids(AlertSet.TEST_SAMPLE)


def test_test_sample_is_written_once_and_read_back(tmp_path: Path) -> None:
    path = tmp_path / "test_sample.json"
    sets = FrozenAlertSets(StubGuard(), path)
    document: dict[str, object] = {
        "name": "test_sample_v1",
        "seed": 1,
        "method": "stratified",
        "alerts": [{"scenario": "heldout", "alert_id": "t-1"}],
    }
    digest = sets.write_test_sample(document)
    assert digest == hashlib.sha256(path.read_bytes()).hexdigest()
    assert b"\r\n" not in path.read_bytes()
    assert sets.alert_ids(AlertSet.TEST_SAMPLE) == (("heldout", "t-1"),)
    with pytest.raises(IntegrityError, match="written once"):
        sets.write_test_sample(document)


def test_malformed_or_unwritable_test_sample_is_refused(tmp_path: Path) -> None:
    with pytest.raises(IntegrityError):
        FrozenAlertSets(StubGuard(), tmp_path / "s.json").write_test_sample({"alerts": []})
    good: dict[str, object] = {"alerts": [{"scenario": "s", "alert_id": "a"}]}
    with pytest.raises(ExternalServiceError):
        FrozenAlertSets(StubGuard(), tmp_path / "missing" / "s.json").write_test_sample(good)
