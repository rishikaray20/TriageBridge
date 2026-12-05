"""Label-aware builder of the stratified test sample (ADR 0019).

Per scenario and per label class (attack, benign) the builder draws a fixed number of
alerts, at most `per_stratum_cap` per (rule id, label) stratum, so floods of one rule do not
dominate. The draw is a seeded walk through a random permutation:

1. pool = the class's alerts sorted by (rule id, alert id);
2. order = `numpy.random.default_rng([seed, h(scenario), h(class)]).permutation(len(pool))`,
   where `h` is the first 8 bytes of the SHA-256 of the name (big-endian), so a scenario's
   draw does not depend on which other scenarios are built with it;
3. walk `order` and take an alert unless its stratum already holds `per_stratum_cap`
   alerts, until the requested number is reached.

Redistribution is deterministic: the slots a full or small stratum cannot fill go to the
next alerts of the same permutation from other strata. In expectation each stratum gets a
share proportional to its size, truncated at the cap. If the class has fewer eligible
alerts than requested (sum over strata of min(size, cap)), all of them are taken and the
shortfall is reported; the other class is never used to fill it.

Finally the selected `(scenario, alert id)` pairs are sorted and put in a seeded random
order, so the frozen run order reveals nothing about labels or rules. The output holds ids
only; the document format is `{"name", "seed", "method", "alerts": [{"scenario",
"alert_id"}]}`.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

import numpy as np
import structlog

from triagebench.domain.errors import ConfigurationError, IntegrityError, NotFoundError
from triagebench.ports.alerts import AlertSource
from triagebench.ports.datasets import ScenarioCatalog
from triagebench.ports.ground_truth import GroundTruthRepository

METHOD_ID = "label-stratified-rule-capped-permutation-v1"
_ORDER = "order"

log = structlog.get_logger(component="test-sample")


@dataclass(frozen=True, slots=True)
class TestSampleRequest:
    """What to draw: scenarios, label method, sizes per scenario and class, cap and seed."""

    __test__ = False  # not a pytest test class despite its name

    name: str
    scenarios: tuple[str, ...]
    label_method: str
    attacks_per_scenario: int
    benign_per_scenario: int
    per_stratum_cap: int
    seed: int

    def __post_init__(self) -> None:
        """Name, method and distinct scenarios given; sizes >= 0, cap >= 1, seed >= 0.

        Raises:
            ConfigurationError: If a value is out of range.
        """
        if not self.name.strip() or not self.label_method.strip():
            raise ConfigurationError("a test sample needs a name and a label method")
        if not self.scenarios or len(set(self.scenarios)) != len(self.scenarios):
            raise ConfigurationError("test sample scenarios must be given once each")
        if min(self.attacks_per_scenario, self.benign_per_scenario, self.seed) < 0:
            raise ConfigurationError("sample sizes and seed must be >= 0")
        if self.per_stratum_cap < 1:
            raise ConfigurationError("per_stratum_cap must be >= 1")

    @property
    def method(self) -> str:
        """Method id with every parameter that shapes the draw."""
        return (
            f"{METHOD_ID}; labels={self.label_method}; attack={self.attacks_per_scenario}; "
            f"benign={self.benign_per_scenario}; cap={self.per_stratum_cap}"
        )


@dataclass(frozen=True, slots=True)
class Shortfall:
    """A scenario class that had fewer eligible alerts than requested."""

    scenario: str
    is_attack: bool
    requested: int
    drawn: int


@dataclass(frozen=True, slots=True)
class TestSample:
    """The drawn `(scenario, alert id)` pairs in their frozen order."""

    __test__ = False  # not a pytest test class despite its name

    name: str
    seed: int
    method: str
    alerts: tuple[tuple[str, str], ...]
    shortfalls: tuple[Shortfall, ...] = ()

    def to_document(self) -> dict[str, object]:
        """The JSON document read by the alert-set source (ids only, no labels)."""
        return {
            "name": self.name,
            "seed": self.seed,
            "method": self.method,
            "alerts": [{"scenario": s, "alert_id": a} for s, a in self.alerts],
        }


def _rng(seed: int, *parts: str) -> np.random.Generator:
    keys = [int.from_bytes(hashlib.sha256(p.encode("utf-8")).digest()[:8], "big") for p in parts]
    return np.random.default_rng([seed, *keys])


def capped_draw(
    pool: list[tuple[str, str]], wanted: int, cap: int, rng: np.random.Generator
) -> list[str]:
    """Alert ids drawn from `(rule id, alert id)` pairs: seeded permutation walk with a cap."""
    ordered = sorted(pool)
    taken: list[str] = []
    per_rule: dict[str, int] = {}
    for index in rng.permutation(len(ordered)):
        if len(taken) >= wanted:
            break
        rule, alert_id = ordered[int(index)]
        if per_rule.get(rule, 0) < cap:
            per_rule[rule] = per_rule.get(rule, 0) + 1
            taken.append(alert_id)
    return taken


class TestSampleBuilder:
    """Builds the stratified test sample from labels and the alerts' rule ids."""

    __test__ = False  # not a pytest test class despite its name

    def __init__(
        self, labels: GroundTruthRepository, alerts: AlertSource, catalog: ScenarioCatalog
    ) -> None:
        """Read labels, alerts (for rule ids) and scenarios through their ports."""
        self._labels = labels
        self._alerts = alerts
        self._catalog = catalog

    def build(self, request: TestSampleRequest) -> TestSample:
        """Draw the sample (see the module docstring).

        Raises:
            NotFoundError: If a scenario has no labels of the method.
            IntegrityError: If a label has no alert.
        """
        pairs: list[tuple[str, str]] = []
        shortfalls: list[Shortfall] = []
        for scenario in request.scenarios:
            drawn, short = self._draw_scenario(scenario, request)
            pairs.extend(drawn)
            shortfalls.extend(short)
        ordered = sorted(pairs)
        order = _rng(request.seed, _ORDER).permutation(len(ordered))
        alerts = tuple(ordered[int(index)] for index in order)
        return TestSample(request.name, request.seed, request.method, alerts, tuple(shortfalls))

    def _draw_scenario(
        self, scenario: str, request: TestSampleRequest
    ) -> tuple[list[tuple[str, str]], list[Shortfall]]:
        pools = self._pools(scenario, request.label_method)
        pairs: list[tuple[str, str]] = []
        shortfalls: list[Shortfall] = []
        for is_attack, wanted in (
            (True, request.attacks_per_scenario),
            (False, request.benign_per_scenario),
        ):
            rng = _rng(request.seed, scenario, "attack" if is_attack else "benign")
            drawn = capped_draw(pools[is_attack], wanted, request.per_stratum_cap, rng)
            pairs.extend((scenario, alert_id) for alert_id in drawn)
            if len(drawn) < wanted:
                shortfalls.append(Shortfall(scenario, is_attack, wanted, len(drawn)))
        log.info("test_sample.scenario", scenario=scenario, drawn=len(pairs))
        return pairs, shortfalls

    def _pools(self, scenario: str, method: str) -> dict[bool, list[tuple[str, str]]]:
        labels = {
            label.alert_id: label.is_attack for label in self._labels.iter_labels(method, scenario)
        }
        if not labels:
            raise NotFoundError(f"no {method} labels for {scenario}; build labels first")
        stream = self._alerts.iter_alerts(self._catalog.get(scenario))
        rules = {alert.id: alert.rule_id for alert in stream}
        pools: dict[bool, list[tuple[str, str]]] = {True: [], False: []}
        for alert_id, is_attack in labels.items():
            rule = rules.get(alert_id)
            if rule is None:
                raise IntegrityError(f"{scenario}: label {alert_id} has no alert")
            pools[is_attack].append((rule, alert_id))
        return pools
