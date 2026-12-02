"""`SplitStore` over `config/splits.yaml`, `splits.manifest.json` and `splits.lock`."""

from __future__ import annotations

import json
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field

from triagebench.domain.errors import ConfigurationError
from triagebench.domain.splits import SplitManifest
from triagebench.ports.reporting import SplitConfig


class _SplitList(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    scenarios: tuple[str, ...]


class _DevSample(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    scenario: str
    size: int = Field(gt=0)
    attack_fraction: float = Field(ge=0.0, le=1.0)
    label_method: str
    seed: int


class _SplitsFile(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    dev: _SplitList
    test: _SplitList
    dev_sample: _DevSample


class FileSplitStore:
    """Reads the human-edited YAML; writes a canonical JSON manifest and a hash lock file."""

    def __init__(self, config_path: Path, manifest_path: Path, lock_path: Path) -> None:
        """Wire the three file locations."""
        self._config_path = config_path
        self._manifest_path = manifest_path
        self._lock_path = lock_path

    def load_config(self) -> SplitConfig:
        """Parse and validate `config/splits.yaml`."""
        try:
            raw = yaml.safe_load(self._config_path.read_text(encoding="utf-8"))
            parsed = _SplitsFile.model_validate(raw)
        except (OSError, ValueError) as exc:
            msg = f"invalid split config {self._config_path}: {exc}"
            raise ConfigurationError(msg) from exc
        sample = parsed.dev_sample
        return SplitConfig(
            dev_scenarios=parsed.dev.scenarios,
            test_scenarios=parsed.test.scenarios,
            dev_sample_scenario=sample.scenario,
            dev_sample_size=sample.size,
            dev_sample_attack_fraction=sample.attack_fraction,
            label_method=sample.label_method,
            seed=sample.seed,
        )

    def save_manifest(self, manifest: SplitManifest) -> None:
        """Write the canonical manifest and its SHA-256 lock."""
        self._manifest_path.parent.mkdir(parents=True, exist_ok=True)
        text = json.dumps(manifest.to_canonical_dict(), indent=2, sort_keys=True) + "\n"
        self._manifest_path.write_text(text, encoding="utf-8")
        self._lock_path.write_text(manifest.content_hash() + "\n", encoding="utf-8")

    def load_manifest(self) -> SplitManifest | None:
        """Read the manifest, or None if it does not exist."""
        if not self._manifest_path.exists():
            return None
        data = json.loads(self._manifest_path.read_text(encoding="utf-8"))
        return SplitManifest(
            dev_scenarios=tuple(data["dev_scenarios"]),
            test_scenarios=tuple(data["test_scenarios"]),
            dev_sample_scenario=data["dev_sample"]["scenario"],
            dev_sample_alert_ids=tuple(data["dev_sample"]["alert_ids"]),
            label_method=data["label_method"],
            seed=int(data["seed"]),
        )

    def load_locked_hash(self) -> str | None:
        """Read the lock file, or None if it does not exist."""
        if not self._lock_path.exists():
            return None
        return self._lock_path.read_text(encoding="utf-8").strip() or None
