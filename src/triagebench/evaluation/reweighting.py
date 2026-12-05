"""Prevalence re-weighting of escalation rate and precision (ADR 0019).

The stratified test sample fixes the number of attack and benign alerts per scenario, so its
attack share is not the scenario's. Rates conditional on the label (recall, FNR, FPR) are
unaffected; escalation rate and precision are not. Re-weighting gives every sampled alert of
scenario `s` the weight

- attack: `w_s * pi_s / A_s`,
- benign: `w_s * (1 - pi_s) / B_s`,

where `pi_s` is the true attack prevalence of the scenario, `A_s` / `B_s` are the sampled
attack / benign alerts, and `w_s` the scenario weight (default 1: every scenario counts the
same; pass the scenario's true alert count to weight by volume). Then

- escalation rate = sum(weight x escalated) / sum(weight)
  = sum_s w_s (pi_s TPR_s + (1 - pi_s) FPR_s) / sum_s w_s,
- precision = sum(weight x escalated x attack) / sum(weight x escalated).

A scenario that has prevalence mass in a class without any sampled alert of that class makes
both estimates undefined (None): that stratum's rate is unknown.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from triagebench.domain.errors import ConfigurationError
from triagebench.evaluation.metrics import Confusion, ScoredDecision


@dataclass(frozen=True, slots=True)
class ReweightedRates:
    """Escalation rate and precision re-weighted to the true prevalence (None if undefined)."""

    escalation_rate: float | None
    precision: float | None

    def to_dict(self) -> dict[str, float | None]:
        """JSON form."""
        return {"escalation_rate": self.escalation_rate, "precision": self.precision}


def _validate(
    prevalence: Mapping[str, float], weights: Mapping[str, float] | None, scenarios: set[str]
) -> None:
    missing = sorted(scenarios - prevalence.keys())
    if missing:
        raise ConfigurationError(f"no attack prevalence given for scenarios {missing}")
    if any(not 0.0 <= value <= 1.0 for value in prevalence.values()):
        raise ConfigurationError("attack prevalence must be in [0, 1]")
    if weights is not None:
        absent = sorted(scenarios - weights.keys())
        if absent or any(weights[name] < 0 for name in scenarios):
            msg = f"scenario weights must be >= 0 and cover {sorted(scenarios)}"
            raise ConfigurationError(msg)


def reweighted_rates(
    decisions: Sequence[ScoredDecision],
    prevalence: Mapping[str, float],
    weights: Mapping[str, float] | None = None,
) -> ReweightedRates:
    """Escalation rate and precision re-weighted to per-scenario attack prevalence.

    Raises:
        ConfigurationError: If a scenario has no prevalence (or weight), or a value is out
            of range.
    """
    groups: dict[str, list[ScoredDecision]] = {}
    for item in decisions:
        groups.setdefault(item.scenario_id, []).append(item)
    _validate(prevalence, weights, set(groups))
    escalated = escalated_attack = total = 0.0
    for name in sorted(groups):
        w = 1.0 if weights is None else weights[name]
        terms = _scenario_terms(Confusion.of(groups[name]), prevalence[name])
        if terms is None:
            return ReweightedRates(None, None)
        escalated_attack += w * terms[0]
        escalated += w * terms[1]
        total += w
    return ReweightedRates(
        escalated / total if total > 0 else None,
        escalated_attack / escalated if escalated > 0 else None,
    )


def _scenario_terms(counts: Confusion, pi: float) -> tuple[float, float] | None:
    """(pi TPR, pi TPR + (1 - pi) FPR) of one scenario, None if a needed class is unsampled."""
    if (pi > 0 and counts.attacks == 0) or (pi < 1 and counts.benign == 0):
        return None
    tpr = counts.tp / counts.attacks if counts.attacks else 0.0
    fpr = counts.fp / counts.benign if counts.benign else 0.0
    return pi * tpr, pi * tpr + (1.0 - pi) * fpr
