"""Joins decision records with labels and computes the per-configuration evaluation.

`EvaluationService.evaluate` takes the records of one experiment, keeps the latest attempt
per (config, alert) (`latest_attempts`), joins each with its label, and reports for every
configuration the point metrics, alert-level and scenario-clustered bootstrap intervals,
per-scenario metrics with macro averages, forced escalations by cause, optional prevalence
re-weighting, and the requested paired comparisons with Holm-adjusted p-values per family.

Infrastructure-forced records (ADR 0020) stay in the primary analysis as the ESCALATE they
were and are counted; `drop_infrastructure=True` is the sensitivity analysis without them.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field

import structlog

from triagebench.domain.errors import ConfigurationError, IntegrityError
from triagebench.domain.experiment import DecisionRecord, latest_attempts
from triagebench.domain.ground_truth import GroundTruthLabel
from triagebench.evaluation.bootstrap import (
    BootstrapSettings,
    Interval,
    alert_bootstrap,
    cluster_bootstrap,
)
from triagebench.evaluation.breakdowns import BreakdownRow, breakdown, by_scenario, macro_average
from triagebench.evaluation.metrics import MetricSummary, ScoredDecision, summarise
from triagebench.evaluation.paired import PairedCounts, PairingMode, holm_adjust, paired_counts
from triagebench.evaluation.reweighting import ReweightedRates, reweighted_rates
from triagebench.ports.ground_truth import GroundTruthRepository

log = structlog.get_logger(component="evaluation")

Joined = tuple[DecisionRecord, GroundTruthLabel]


@dataclass(frozen=True, slots=True)
class ComparisonRequest:
    """One paired comparison of configuration A against B, within a Holm family."""

    config_a: str
    config_b: str
    mode: PairingMode = PairingMode.FALSE_DISMISSAL
    family: str = "confirmatory"

    def __post_init__(self) -> None:
        """Two different configurations and a family name."""
        if self.config_a == self.config_b or not self.family.strip():
            raise ConfigurationError("a comparison needs two different configs and a family")


@dataclass(frozen=True, slots=True)
class EvaluationOptions:
    """How to evaluate: label method, bootstrap, sensitivity switch, comparisons, prevalence.

    `prevalence` (scenario -> true attack share) turns on the re-weighted escalation rate
    and precision; `scenario_weights` weights scenarios in it (default: equal).
    """

    label_method: str
    bootstrap: BootstrapSettings = field(default_factory=BootstrapSettings)
    drop_infrastructure: bool = False
    cluster: bool = True
    comparisons: tuple[ComparisonRequest, ...] = ()
    prevalence: Mapping[str, float] | None = None
    scenario_weights: Mapping[str, float] | None = None


def _intervals_dict(intervals: Mapping[str, Interval | None] | None) -> object:
    if intervals is None:
        return None
    return {name: None if value is None else value.to_dict() for name, value in intervals.items()}


@dataclass(frozen=True, slots=True)
class ConfigEvaluation:
    """Everything reported for one configuration."""

    config_id: str
    label: str
    strategy: str
    model: str
    summary: MetricSummary
    intervals: Mapping[str, Interval | None]
    cluster_intervals: Mapping[str, Interval | None] | None
    by_scenario: tuple[BreakdownRow, ...]
    forced_by_cause: Mapping[str, int]
    dropped_infrastructure: int = 0
    reweighted: ReweightedRates | None = None
    # The same metrics without decisions forced by budget, server, parse or internal
    # failure (SYSTEM_FORCED_CAUSES): what the strategy itself decided.
    excluding_system_forced: MetricSummary | None = None
    excluding_intervals: Mapping[str, Interval | None] | None = None

    def to_dict(self) -> dict[str, object]:
        """JSON form."""
        return {
            "config_id": self.config_id,
            "label": self.label,
            "strategy": self.strategy,
            "model": self.model,
            "metrics": self.summary.to_dict(),
            "intervals": _intervals_dict(self.intervals),
            "cluster_intervals": _intervals_dict(self.cluster_intervals),
            "by_scenario": [row.to_dict() for row in self.by_scenario],
            "macro": {
                "fnr": macro_average(self.by_scenario, "fnr"),
                "escalation_rate": macro_average(self.by_scenario, "escalation_rate"),
            },
            "forced_by_cause": dict(self.forced_by_cause),
            "dropped_infrastructure": self.dropped_infrastructure,
            "reweighted": None if self.reweighted is None else self.reweighted.to_dict(),
            "excluding_system_forced": (
                None
                if self.excluding_system_forced is None
                else {
                    "metrics": self.excluding_system_forced.to_dict(),
                    "intervals": _intervals_dict(self.excluding_intervals),
                }
            ),
        }


@dataclass(frozen=True, slots=True)
class ComparisonRow:
    """One paired comparison with its raw and Holm-adjusted p-value."""

    request: ComparisonRequest
    counts: PairedCounts
    p_holm: float

    def to_dict(self) -> dict[str, object]:
        """JSON form; `success_*` is accuracy (correctness) or recall (false dismissal)."""
        c = self.counts
        return {
            "family": self.request.family,
            "mode": str(self.request.mode),
            "config_a": self.request.config_a,
            "config_b": self.request.config_b,
            "pairs": c.pairs,
            "both": c.both,
            "only_a": c.only_a,
            "only_b": c.only_b,
            "neither": c.neither,
            "success_a": c.success_a,
            "success_b": c.success_b,
            "p_value": c.p_value,
            "p_holm": self.p_holm,
        }


@dataclass(frozen=True, slots=True)
class EvaluationReport:
    """The evaluation of one experiment."""

    experiment_id: str
    options: EvaluationOptions
    configs: tuple[ConfigEvaluation, ...]
    comparisons: tuple[ComparisonRow, ...]

    def to_dict(self) -> dict[str, object]:
        """JSON form."""
        settings = self.options.bootstrap
        return {
            "experiment_id": self.experiment_id,
            "label_method": self.options.label_method,
            "drop_infrastructure": self.options.drop_infrastructure,
            "bootstrap": {
                "resamples": settings.resamples,
                "seed": settings.seed,
                "confidence": settings.confidence,
                "method": "percentile",
            },
            "configs": [config.to_dict() for config in self.configs],
            "comparisons": [row.to_dict() for row in self.comparisons],
        }


def compare(
    groups: Mapping[str, Sequence[ScoredDecision]], requests: Sequence[ComparisonRequest]
) -> tuple[ComparisonRow, ...]:
    """Paired comparisons with Holm adjustment within each family.

    Raises:
        ConfigurationError: If a request names an unknown configuration.
    """
    named = {r.config_a for r in requests} | {r.config_b for r in requests}
    unknown = sorted(named - set(groups))
    if unknown:
        raise ConfigurationError(f"comparison names unknown configurations {unknown}")
    counts = [paired_counts(groups[r.config_a], groups[r.config_b], r.mode) for r in requests]
    adjusted = [0.0] * len(requests)
    for family in sorted({r.family for r in requests}):
        members = [i for i, r in enumerate(requests) if r.family == family]
        holm = holm_adjust([counts[i].p_value for i in members])
        for index, p in zip(members, holm, strict=True):
            adjusted[index] = p
    return tuple(ComparisonRow(r, c, p) for r, c, p in zip(requests, counts, adjusted, strict=True))


class EvaluationService:
    """Scores decision records against ground truth (the label-aware end of Phase 3)."""

    def __init__(self, labels: GroundTruthRepository) -> None:
        """Read labels from `labels`."""
        self._labels = labels

    def join(self, records: Iterable[DecisionRecord], label_method: str) -> tuple[Joined, ...]:
        """Latest attempt per (config, alert) joined with its label, in record key order.

        Raises:
            IntegrityError: If a decided alert has no label of the method.
        """
        latest = latest_attempts(records)
        labels: dict[str, dict[str, GroundTruthLabel]] = {}
        for scenario in sorted({record.scenario_id for record in latest}):
            stream = self._labels.iter_labels(label_method, scenario)
            labels[scenario] = {label.alert_id: label for label in stream}
        joined: list[Joined] = []
        for record in latest:
            label = labels[record.scenario_id].get(record.alert_id)
            if label is None:
                msg = f"{record.scenario_id} alert {record.alert_id} has no {label_method} label"
                raise IntegrityError(msg)
            joined.append((record, label))
        return tuple(joined)

    def score(
        self, records: Iterable[DecisionRecord], label_method: str
    ) -> tuple[ScoredDecision, ...]:
        """Scored decisions of the latest attempts (all of them, infrastructure included)."""
        return tuple(ScoredDecision.join(r, lab) for r, lab in self.join(records, label_method))

    def evaluate(
        self, records: Sequence[DecisionRecord], options: EvaluationOptions
    ) -> EvaluationReport:
        """Evaluate the records of one experiment (see the module docstring).

        Raises:
            ConfigurationError: If the records span several experiments or none, or a
                comparison names an unknown configuration.
            IntegrityError: If a decided alert has no label.
        """
        experiments = sorted({record.experiment_id for record in records})
        if len(experiments) != 1:
            raise ConfigurationError(f"evaluate one experiment at a time, got {experiments}")
        meta = {r.config_id: (r.config_label, r.strategy, r.model) for r in records}
        groups: dict[str, list[ScoredDecision]] = {}
        for item in self.score(records, options.label_method):
            groups.setdefault(item.config_id, []).append(item)
        kept = {cid: _kept(items, options) for cid, items in groups.items()}
        configs = tuple(
            _evaluate_config(cid, meta[cid], groups[cid], kept[cid], options)
            for cid in sorted(groups, key=lambda cid: (meta[cid], cid))
        )
        comparisons = compare(kept, options.comparisons)
        log.info("evaluation.done", experiment_id=experiments[0], configs=len(configs))
        return EvaluationReport(experiments[0], options, configs, comparisons)


def _kept(items: Sequence[ScoredDecision], options: EvaluationOptions) -> list[ScoredDecision]:
    if not options.drop_infrastructure:
        return list(items)
    return [item for item in items if not item.infrastructure_forced]


def _evaluate_config(
    config_id: str,
    meta: tuple[str, str, str],
    every: Sequence[ScoredDecision],
    kept: Sequence[ScoredDecision],
    options: EvaluationOptions,
) -> ConfigEvaluation:
    settings = options.bootstrap
    causes = Counter(str(item.forced_cause) for item in every if item.forced_cause is not None)
    decided = [item for item in kept if not item.system_forced]
    return ConfigEvaluation(
        config_id=config_id,
        label=meta[0],
        strategy=meta[1],
        model=meta[2],
        summary=summarise(kept),
        intervals=alert_bootstrap(kept, settings),
        cluster_intervals=cluster_bootstrap(kept, settings) if options.cluster else None,
        by_scenario=breakdown(kept, by_scenario()),
        forced_by_cause=dict(sorted(causes.items())),
        dropped_infrastructure=len(every) - len(kept),
        reweighted=(
            None
            if options.prevalence is None
            else reweighted_rates(kept, options.prevalence, options.scenario_weights)
        ),
        excluding_system_forced=summarise(decided),
        excluding_intervals=alert_bootstrap(decided, settings),
    )
