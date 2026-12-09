"""`EnvironmentProbe` from the local process: git, lock file, prompts, configs, platform.

Git facts come from the `git` executable (`rev-parse HEAD`, `status --porcelain`; any
output of the latter, untracked files included, means dirty). Every file is hashed with
SHA-256 over its bytes, CRLF normalised to LF (see `sha256_file`). Prompt templates are
keyed `name@vN` exactly as the Jinja renderer names them; config files by file name.
Model digests and the split hash come from injected callables, so this adapter does no
HTTP (the container passes an Ollama lookup).
"""

from __future__ import annotations

import hashlib
import os
import platform
import shutil
import subprocess
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from triagebench.adapters.prompts.jinja import JinjaPromptRenderer
from triagebench.domain.errors import ConfigurationError, ExternalServiceError, NotFoundError
from triagebench.domain.experiment import EnvironmentCapture

_GIT_TIMEOUT_SECONDS = 30

type ModelDigests = Callable[[Sequence[str]], Mapping[str, str]]
"""Returns `{model: digest}` for the given model names (models without one may be absent)."""


@dataclass(frozen=True, slots=True)
class ProbeSources:
    """Where the probed files live."""

    repo_root: Path
    prompts_dir: Path
    config_paths: tuple[Path, ...]
    environment_doc: Path | None = None


def sha256_file(path: Path) -> str:
    """SHA-256 of a file's bytes with CRLF normalised to LF.

    The repository stores text with `eol=lf` (`.gitattributes`), but a Windows checkout or
    editor may write CRLF; normalising keeps the reproducibility key independent of that.

    Raises:
        NotFoundError: If the file does not exist.
        ExternalServiceError: If it cannot be read.
    """
    try:
        content = path.read_bytes()
    except FileNotFoundError as error:
        msg = f"file to hash not found: {path}"
        raise NotFoundError(msg) from error
    except OSError as error:
        msg = f"cannot read {path}: {error}"
        raise ExternalServiceError(msg) from error
    return hashlib.sha256(content.replace(b"\r\n", b"\n")).hexdigest()


def _now() -> datetime:
    return datetime.now(UTC)


class ProcessEnvironmentProbe:
    """Captures the environment of this process and checkout."""

    def __init__(
        self,
        sources: ProbeSources,
        model_digests: ModelDigests,
        split_hash: Callable[[], str],
        clock: Callable[[], datetime] = _now,
        extra_hashes: Callable[[], Mapping[str, str]] | None = None,
    ) -> None:
        """Wire file locations, model digests, the split hash, a clock and extra hashes.

        `extra_hashes` adds named hashes of things that are not files (the `toolset`
        fingerprint of tool schemas) to `config_hashes`.
        """
        self._sources = sources
        self._model_digests = model_digests
        self._split_hash = split_hash
        self._clock = clock
        self._extra_hashes = extra_hashes

    def capture(self, models: Sequence[str]) -> EnvironmentCapture:
        """Capture everything a run depends on.

        Raises:
            ExternalServiceError: If git fails or is missing, or a file cannot be read.
            NotFoundError: If `uv.lock` or a config file is missing.
            ConfigurationError: If two config files share a name or a prompt is misnamed.
        """
        root = self._sources.repo_root
        return EnvironmentCapture(
            captured_at=self._clock(),
            git_sha=_git(root, "rev-parse", "HEAD").strip(),
            git_dirty=bool(_git(root, "status", "--porcelain").strip()),
            uv_lock_sha256=sha256_file(root / "uv.lock"),
            split_hash=self._split_hash(),
            model_digests=dict(self._model_digests(models)),
            prompt_templates=self._prompt_hashes(),
            config_hashes=self._config_hashes(),
            python=platform.python_version(),
            platform=platform.platform(),
            hardware=self._hardware(),
        )

    def _prompt_hashes(self) -> dict[str, str]:
        prompts = self._sources.prompts_dir
        renderer = JinjaPromptRenderer(prompts)
        return {
            name: sha256_file(prompts / renderer.path_of(name)) for name in renderer.templates()
        }

    def _config_hashes(self) -> dict[str, str]:
        hashes: dict[str, str] = {}
        for path in self._sources.config_paths:
            if path.name in hashes:
                msg = f"two config files are named {path.name}; names key the capture"
                raise ConfigurationError(msg)
            hashes[path.name] = sha256_file(path)
        if self._extra_hashes is not None:
            hashes.update(self._extra_hashes())
        return hashes

    def _hardware(self) -> str:
        summary = f"{platform.machine()} {platform.processor()} cpus={os.cpu_count()}".strip()
        doc = self._sources.environment_doc
        if doc is None or not doc.is_file():
            return summary
        try:
            text = doc.read_text(encoding="utf-8")
        except OSError as error:
            msg = f"cannot read {doc}: {error}"
            raise ExternalServiceError(msg) from error
        return f"{summary}\n\n{text}"


def _git(repo: Path, *args: str) -> str:
    executable = shutil.which("git")
    if executable is None:
        msg = "git is not installed or not on PATH"
        raise ExternalServiceError(msg)
    try:
        completed = subprocess.run(  # noqa: S603 - git resolved by shutil.which, fixed args
            [executable, "-C", str(repo), *args],
            capture_output=True,
            text=True,
            check=True,
            timeout=_GIT_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.SubprocessError) as error:
        detail = getattr(error, "stderr", "") or str(error)
        msg = f"git {' '.join(args)} failed in {repo}: {detail}".strip()
        raise ExternalServiceError(msg) from error
    return completed.stdout
