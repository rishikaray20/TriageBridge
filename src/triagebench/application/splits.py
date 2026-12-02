"""Use cases: freeze evaluation splits and guard them against silent change (ADR 0007)."""

from __future__ import annotations

import random
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from triagebench.domain.alert import Alert
from triagebench.domain.errors import IntegrityError
from triagebench.domain.ground_truth import GroundTruthLabel
from triagebench.domain.splits import SplitManifest
from triagebench.ports.alerts import AlertSource
from triagebench.ports.datasets import ScenarioCatalog
from triagebench.ports.ground_truth import GroundTruthRepository
from triagebench.ports.reporting import SplitConfig, SplitStore


class SplitChangedError(IntegrityError):
    """The frozen split manifest or its configuration changed since it was frozen."""


@dataclass(frozen=True, slots=True)
class FreezeResult:
    """The frozen manifest and its content hash."""

    manifest: SplitManifest
    content_hash: str


def stratified_sample(
    alerts: Sequence[Alert],
    labels: Mapping[str, GroundTruthLabel],
    size: int,
    attack_fraction: float,
    seed: int,
) -> tuple[str, ...]:
    """Pick `size` alert ids: `attack_fraction` attacks, the rest benign.

    Inside each stratum, alerts are grouped by rule id and picked round-robin over rules
    (rules in sorted order, alerts shuffled with `seed`), so rare rules are represented.

    Raises:
        IntegrityError: If a stratum has fewer alerts than its quota.
    """
    attack_quota = round(size * attack_fraction)
    strata = {True: attack_quota, False: size - attack_quota}
    rng = random.Random(seed)  # noqa: S311 - reproducible sampling, not cryptography
    chosen: list[str] = []
    for is_attack, quota in strata.items():
        pool = [a for a in alerts if a.id in labels and labels[a.id].is_attack == is_attack]
        if len(pool) < quota:
            msg = f"need {quota} {'attack' if is_attack else 'benign'} alerts, have {len(pool)}"
            raise IntegrityError(msg)
        chosen.extend(_round_robin_by_rule(pool, quota, rng))
    return tuple(sorted(chosen))


def _round_robin_by_rule(pool: Sequence[Alert], quota: int, rng: random.Random) -> list[str]:
    by_rule: defaultdict[str, list[str]] = defaultdict(list)
    for alert in sorted(pool, key=lambda item: item.id):
        by_rule[alert.rule_id].append(alert.id)
    queues = [by_rule[rule] for rule in sorted(by_rule)]
    for queue in queues:
        rng.shuffle(queue)
    picked: list[str] = []
    while len(picked) < quota:
        for queue in queues:
            if queue and len(picked) < quota:
                picked.append(queue.pop())
    return picked


class SplitFreezeService:
    """Builds the manifest from `config/splits.yaml` and the dev-sample scenario's alerts."""

    def __init__(
        self,
        store: SplitStore,
        catalog: ScenarioCatalog,
        alerts: AlertSource,
        labels: GroundTruthRepository,
    ) -> None:
        """Wire the store, catalogue, alert source and label repository."""
        self._store = store
        self._catalog = catalog
        self._alerts = alerts
        self._labels = labels

    def freeze(self) -> FreezeResult:
        """Sample the dev set, write the manifest and its lock, and return both."""
        config = self._store.load_config()
        scenario = self._catalog.get(config.dev_sample_scenario)
        alerts = [alert.without_raw() for alert in self._alerts.iter_alerts(scenario)]
        labels = {
            label.alert_id: label
            for label in self._labels.iter_labels(config.label_method, scenario.name)
        }
        sample = stratified_sample(
            alerts, labels, config.dev_sample_size, config.dev_sample_attack_fraction, config.seed
        )
        manifest = SplitManifest(
            dev_scenarios=config.dev_scenarios,
            test_scenarios=config.test_scenarios,
            dev_sample_scenario=config.dev_sample_scenario,
            dev_sample_alert_ids=sample,
            label_method=config.label_method,
            seed=config.seed,
        )
        self._store.save_manifest(manifest)
        return FreezeResult(manifest, manifest.content_hash())


class SplitGuard:
    """Refuses to proceed when frozen splits changed, unless explicitly allowed."""

    def __init__(self, store: SplitStore) -> None:
        """Wire the split store."""
        self._store = store

    def verify(self, *, allow_change: bool = False) -> SplitManifest:
        """Return the frozen manifest after checking it against its lock and the config.

        Raises:
            SplitChangedError: If anything changed and `allow_change` is False, or if the
                splits were never frozen.
        """
        manifest = self._store.load_manifest()
        locked = self._store.load_locked_hash()
        if manifest is None or locked is None:
            msg = "splits are not frozen; run `tb splits freeze` first"
            raise SplitChangedError(msg)
        problems = _differences(manifest, locked, self._store.load_config())
        if problems and not allow_change:
            msg = "frozen splits changed: " + "; ".join(problems)
            raise SplitChangedError(msg)
        return manifest


def _differences(manifest: SplitManifest, locked_hash: str, config: SplitConfig) -> list[str]:
    problems: list[str] = []
    if manifest.content_hash() != locked_hash:
        problems.append("manifest hash differs from config/splits.lock")
    if sorted(manifest.dev_scenarios) != sorted(config.dev_scenarios):
        problems.append("dev scenarios in config differ from the manifest")
    if sorted(manifest.test_scenarios) != sorted(config.test_scenarios):
        problems.append("test scenarios in config differ from the manifest")
    if manifest.label_method != config.label_method or manifest.seed != config.seed:
        problems.append("label method or seed in config differ from the manifest")
    return problems
