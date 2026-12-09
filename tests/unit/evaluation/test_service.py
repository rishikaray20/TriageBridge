from __future__ import annotations

import json
from dataclasses import replace

import pytest

from tests.fakes import InMemoryGroundTruthRepository
from tests.fakes_evaluation import record
from triagebench.domain.errors import ConfigurationError, IntegrityError
from triagebench.domain.experiment import DecisionRecord
from triagebench.domain.ground_truth import GroundTruthLabel
from triagebench.domain.triage import ForcedCause
from triagebench.evaluation.bootstrap import BootstrapSettings
from triagebench.evaluation.paired import PairingMode
from triagebench.evaluation.service import (
    ComparisonRequest,
    EvaluationOptions,
    EvaluationService,
)

pytestmark = pytest.mark.unit

METHOD = "m-v1"
TRUTH = {"x1": True, "x2": True, "x3": False, "x4": False, "y1": True, "y2": False}
INFRA = ForcedCause.INFRASTRUCTURE
FAST = BootstrapSettings(resamples=500, seed=7)


def _scenario(alert_id: str) -> str:
    return "s1" if alert_id.startswith("x") else "s2"


def _repo() -> InMemoryGroundTruthRepository:
    repo = InMemoryGroundTruthRepository()
    repo.save_labels(
        GroundTruthLabel(
            alert_id=alert_id,
            scenario_id=_scenario(alert_id),
            is_attack=attack,
            label_source="synthetic",
            labelling_method_version=METHOD,
            attack_step="scan" if attack else None,
        )
        for alert_id, attack in TRUTH.items()
    )
    return repo


def _rec(
    alert_id: str,
    config: str,
    *,
    escalate: bool,
    forced: ForcedCause | None = None,
    attempt: int = 1,
    experiment: str = "exp-1",
) -> DecisionRecord:
    return record(
        alert_id,
        escalate=escalate,
        config=config,
        label="react" if config == "cfg-a" else "es",
        scenario=_scenario(alert_id),
        forced=forced,
        attempt=attempt,
        experiment=experiment,
    )


def _records() -> list[DecisionRecord]:
    # cfg-a (react): TP x2; FN x1, y1; FP x3; TN x4, y2.  FNR = 2 / 3.
    # cfg-b (es):    TP x1, x2, y1; FP x3 (infrastructure-forced), y2; TN x4.  FNR = 0.
    return [
        _rec("x1", "cfg-a", escalate=True, forced=INFRA, attempt=1),
        _rec("x1", "cfg-a", escalate=False, attempt=2),
        _rec("x2", "cfg-a", escalate=True),
        _rec("x3", "cfg-a", escalate=True),
        _rec("x4", "cfg-a", escalate=False),
        _rec("y1", "cfg-a", escalate=False),
        _rec("y2", "cfg-a", escalate=False),
        _rec("x1", "cfg-b", escalate=True),
        _rec("x2", "cfg-b", escalate=True),
        _rec("x3", "cfg-b", escalate=True, forced=INFRA),
        _rec("x4", "cfg-b", escalate=False),
        _rec("y1", "cfg-b", escalate=True),
        _rec("y2", "cfg-b", escalate=True, forced=ForcedCause.GATE),
    ]


COMPARISONS = (
    ComparisonRequest("cfg-b", "cfg-a", PairingMode.FALSE_DISMISSAL, "confirmatory"),
    ComparisonRequest("cfg-b", "cfg-a", PairingMode.CORRECTNESS, "exploratory"),
)


def _evaluate(**changes: object) -> dict[str, object]:
    options = EvaluationOptions(METHOD, FAST, comparisons=COMPARISONS)
    report = EvaluationService(_repo()).evaluate(_records(), replace(options, **changes))  # type: ignore[arg-type]
    body = report.to_dict()
    json.dumps(body)  # JSON-serialisable
    return body


def test_primary_analysis_by_hand() -> None:
    body = _evaluate()
    configs = body["configs"]
    assert isinstance(configs, list)
    es, react = configs  # sorted by label: "es" < "react"
    assert (es["label"], react["label"]) == ("es", "react")
    assert react["metrics"]["fnr"] == pytest.approx(2 / 3)
    assert react["metrics"]["escalation_rate"] == pytest.approx(2 / 6)
    assert es["metrics"]["fnr"] == 0.0
    assert es["metrics"]["escalation_rate"] == pytest.approx(5 / 6)
    assert es["metrics"]["infrastructure_forced"] == 1
    assert es["forced_by_cause"] == {"gate": 1, "infrastructure": 1}
    assert react["forced_by_cause"] == {}  # the infrastructure attempt was superseded
    assert es["dropped_infrastructure"] == 0
    # Per scenario: react FNR s1 = 1/2, s2 = 1/1 -> macro 0.75.
    assert react["macro"]["fnr"] == pytest.approx(0.75)
    assert react["intervals"]["fnr"]["valid_resamples"] > 0
    assert react["cluster_intervals"]["fnr"] is not None
    assert react["reweighted"] is None
    assert body["bootstrap"] == {
        "resamples": 500,
        "seed": 7,
        "confidence": 0.95,
        "method": "percentile",
    }


def test_comparisons_by_hand() -> None:
    rows = _evaluate()["comparisons"]
    assert isinstance(rows, list)
    dismissal, correctness = rows
    # Attacks x1, x2, y1: es escalates all, react only x2 -> b = 2, c = 0, p = 2 / 4.
    assert (dismissal["only_a"], dismissal["only_b"], dismissal["both"]) == (2, 0, 1)
    assert dismissal["p_value"] == pytest.approx(0.5)
    assert dismissal["p_holm"] == pytest.approx(0.5)  # family of one
    # Correct: es x1 x2 x4 y1, react x2 x4 y2 -> b = 2 (x1, y1), c = 1 (y2), p = 8 / 8.
    assert (correctness["only_a"], correctness["only_b"], correctness["neither"]) == (2, 1, 1)
    assert correctness["p_value"] == 1.0


def test_holm_is_applied_within_each_family() -> None:
    family = (
        ComparisonRequest("cfg-b", "cfg-a", PairingMode.FALSE_DISMISSAL, "h1"),
        ComparisonRequest("cfg-a", "cfg-b", PairingMode.FALSE_DISMISSAL, "h1"),
    )
    rows = _evaluate(comparisons=family)["comparisons"]
    assert isinstance(rows, list)
    assert [row["p_holm"] for row in rows] == pytest.approx([1.0, 1.0])  # 2 x 0.5


def test_sensitivity_drops_infrastructure_forced_records() -> None:
    body = _evaluate(drop_infrastructure=True, cluster=False)
    es = body["configs"][0]  # type: ignore[index]
    assert es["metrics"]["n"] == 5
    assert es["metrics"]["escalation_rate"] == pytest.approx(4 / 5)
    assert es["dropped_infrastructure"] == 1
    assert es["forced_by_cause"] == {"gate": 1, "infrastructure": 1}  # still counted
    assert es["cluster_intervals"] is None
    correctness = body["comparisons"][1]  # type: ignore[index]
    assert correctness["pairs"] == 5  # x3 is no longer paired


def test_prevalence_reweighting_option() -> None:
    body = _evaluate(prevalence={"s1": 0.5, "s2": 0.5})
    react = body["configs"][1]  # type: ignore[index]
    # s1: TPR 1/2, FPR 1/2 -> ER 0.5 (attack part 0.25); s2: TPR 0, FPR 0 -> ER 0.
    assert react["reweighted"] == {"escalation_rate": 0.25, "precision": 0.5}


def test_score_keeps_latest_attempts() -> None:
    scored = EvaluationService(_repo()).score(_records(), METHOD)
    assert len(scored) == 12
    first = next(s for s in scored if s.config_id == "cfg-a" and s.alert_id == "x1")
    assert not first.escalated


def test_errors() -> None:
    service = EvaluationService(_repo())
    options = EvaluationOptions(METHOD, FAST)
    with pytest.raises(ConfigurationError, match="one experiment"):
        service.evaluate(
            [*_records(), _rec("x1", "cfg-c", escalate=True, experiment="exp-2")], options
        )
    with pytest.raises(ConfigurationError, match="one experiment"):
        service.evaluate([], options)
    with pytest.raises(ConfigurationError, match="unknown"):
        service.evaluate(
            _records(), replace(options, comparisons=(ComparisonRequest("cfg-a", "nope"),))
        )
    with pytest.raises(IntegrityError, match="no m-v1 label"):
        service.evaluate([_rec("x9", "cfg-a", escalate=True)], options)
    with pytest.raises(ConfigurationError):
        ComparisonRequest("cfg-a", "cfg-a")


@pytest.mark.parametrize("cause", [ForcedCause.BUDGET, INFRA, ForcedCause.PARSE])
def test_system_forced_decisions_are_reported_separately(cause: ForcedCause) -> None:
    # Issue 1: a budget/server/parse-forced ESCALATE on an attack hides a possible false
    # dismissal; the second view keeps only what the strategy decided itself.
    records = [
        _rec("x1", "cfg-a", escalate=True, forced=cause),
        _rec("x2", "cfg-a", escalate=False),
        _rec("x3", "cfg-a", escalate=True, forced=ForcedCause.GATE),
        _rec("x4", "cfg-a", escalate=False),
    ]
    report = EvaluationService(_repo()).evaluate(records, EvaluationOptions(METHOD, FAST))
    (config,) = report.configs
    assert config.summary.system_forced == 1
    assert config.summary.confusion.fnr == pytest.approx(1 / 2)
    decided = config.excluding_system_forced
    assert decided is not None
    assert decided.confusion.n == 3  # the gate-forced escalation is the strategy's own
    assert decided.confusion.fnr == pytest.approx(1.0)
    assert decided.confusion.escalation_rate == pytest.approx(1 / 3)
    as_json = config.to_dict()["excluding_system_forced"]
    assert isinstance(as_json, dict)
    assert as_json["metrics"]["fnr"] == pytest.approx(1.0)
    assert "fnr" in as_json["intervals"]
