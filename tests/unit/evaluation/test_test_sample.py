from __future__ import annotations

from collections import Counter

import numpy as np
import pytest

from tests.builders import alert
from tests.fakes import InMemoryAlertSource, InMemoryGroundTruthRepository
from tests.fakes_baselines import InMemoryScenarioCatalog
from triagebench.domain.alert import Alert
from triagebench.domain.errors import ConfigurationError, IntegrityError, NotFoundError
from triagebench.domain.ground_truth import GroundTruthLabel
from triagebench.evaluation.test_sample import (
    METHOD_ID,
    Shortfall,
    TestSampleBuilder,
    TestSampleRequest,
    capped_draw,
)

pytestmark = pytest.mark.unit

METHOD = "m-v1"
# Synthetic strata per scenario: (rule id, is_attack, alerts).
STRATA = (("R1", True, 10), ("R2", True, 2), ("R3", True, 1), ("B1", False, 20), ("B2", False, 3))


def _world(
    names: tuple[str, ...],
) -> tuple[list[Alert], InMemoryGroundTruthRepository, dict[str, tuple[str, bool]]]:
    alerts: list[Alert] = []
    repo = InMemoryGroundTruthRepository()
    truth: dict[str, tuple[str, bool]] = {}
    for name in names:
        for rule, is_attack, size in STRATA:
            for index in range(size):
                alert_id = f"{name}-{rule}-{index:03d}"
                alerts.append(alert(alert_id, rule_id=rule, scenario_id=name))
                truth[alert_id] = (rule, is_attack)
                repo.save_labels(
                    [
                        GroundTruthLabel(
                            alert_id=alert_id,
                            scenario_id=name,
                            is_attack=is_attack,
                            label_source="synthetic",
                            labelling_method_version=METHOD,
                            attack_step="scan" if is_attack else None,
                        )
                    ]
                )
    return alerts, repo, truth


def _builder(names: tuple[str, ...]) -> tuple[TestSampleBuilder, dict[str, tuple[str, bool]]]:
    alerts, repo, truth = _world(names)
    catalog = InMemoryScenarioCatalog(names)
    return TestSampleBuilder(repo, InMemoryAlertSource(alerts), catalog), truth


def _request(scenarios: tuple[str, ...] = ("syn-a", "syn-b"), **changes: int) -> TestSampleRequest:
    values = {"attacks": 5, "benign": 4, "cap": 3, "seed": 20261205, **changes}
    return TestSampleRequest(
        name="synthetic",
        scenarios=scenarios,
        label_method=METHOD,
        attacks_per_scenario=values["attacks"],
        benign_per_scenario=values["benign"],
        per_stratum_cap=values["cap"],
        seed=values["seed"],
    )


def test_sizes_cap_and_classes_per_scenario() -> None:
    builder, truth = _builder(("syn-a", "syn-b"))
    sample = builder.build(_request())
    assert len(sample.alerts) == 2 * (5 + 4)
    assert len(set(sample.alerts)) == len(sample.alerts)
    for scenario in ("syn-a", "syn-b"):
        ids = [a for s, a in sample.alerts if s == scenario]
        assert sum(truth[a][1] for a in ids) == 5
        per_rule = Counter(truth[a][0] for a in ids)
        assert max(per_rule.values()) <= 3
    assert sample.shortfalls == ()


def test_same_seed_same_sample_and_document_format() -> None:
    builder, _ = _builder(("syn-a", "syn-b"))
    first = builder.build(_request())
    assert first == builder.build(_request())
    document = first.to_document()
    assert set(document) == {"name", "seed", "method", "alerts"}
    assert document["seed"] == 20261205
    assert str(document["method"]).startswith(METHOD_ID)
    alerts = document["alerts"]
    assert isinstance(alerts, list)
    assert alerts[0] == {"scenario": first.alerts[0][0], "alert_id": first.alerts[0][1]}
    other = builder.build(_request(seed=1))
    assert set(other.alerts) != set(first.alerts)


def test_scenario_draw_does_not_depend_on_other_scenarios() -> None:
    builder, _ = _builder(("syn-a", "syn-b"))
    both = builder.build(_request(("syn-a", "syn-b")))
    alone = builder.build(_request(("syn-b",)))
    assert {p for p in both.alerts if p[0] == "syn-b"} == set(alone.alerts)


def test_short_class_takes_every_eligible_alert_and_reports_it() -> None:
    builder, truth = _builder(("syn-a",))
    # Attack capacity with cap 3: R1 3 + R2 2 + R3 1 = 6 < 8.
    sample = builder.build(_request(("syn-a",), attacks=8, benign=0))
    assert sample.shortfalls == (Shortfall("syn-a", True, 8, 6),)
    rules = Counter(truth[a][0] for _, a in sample.alerts)
    assert rules == {"R1": 3, "R2": 2, "R3": 1}


def test_capped_draw_redistributes_deterministically() -> None:
    pool = [("big", f"b{i:02d}") for i in range(50)] + [("small", "s0")]
    first = capped_draw(pool, 3, 2, np.random.default_rng(5))
    assert first == capped_draw(list(reversed(pool)), 3, 2, np.random.default_rng(5))
    # Only one "small" alert exists, so at most 2 + 1 = 3 alerts can be drawn.
    assert sorted(first)[-1] == "s0"
    assert len(capped_draw(pool, 10, 2, np.random.default_rng(5))) == 3
    assert capped_draw(pool, 0, 2, np.random.default_rng(5)) == []


def test_missing_labels_and_orphan_labels_are_refused() -> None:
    builder, _ = _builder(("syn-a",))
    with pytest.raises(NotFoundError):
        builder.build(TestSampleRequest("n", ("syn-a",), "other-method", 1, 1, 1, 0))
    alerts, repo, _ = _world(("syn-a",))
    catalog = InMemoryScenarioCatalog(("syn-a",))
    orphaned = TestSampleBuilder(repo, InMemoryAlertSource(alerts[1:]), catalog)
    with pytest.raises(IntegrityError):
        orphaned.build(_request(("syn-a",)))


@pytest.mark.parametrize(
    "changes",
    [
        {"name": " "},
        {"label_method": ""},
        {"scenarios": ()},
        {"scenarios": ("syn-a", "syn-a")},
        {"attacks_per_scenario": -1},
        {"seed": -1},
        {"per_stratum_cap": 0},
    ],
)
def test_request_is_validated(changes: dict[str, object]) -> None:
    values: dict[str, object] = {
        "name": "n",
        "scenarios": ("syn-a",),
        "label_method": METHOD,
        "attacks_per_scenario": 1,
        "benign_per_scenario": 1,
        "per_stratum_cap": 1,
        "seed": 0,
        **changes,
    }
    with pytest.raises(ConfigurationError):
        TestSampleRequest(**values)  # type: ignore[arg-type]
