"""Metric breakdowns by scenario, rule group, attack step and model size band.

A key function maps a scored decision to the groups it belongs to; a decision may belong to
several groups (an alert with rule groups `("web", "attack")` counts in both), so group
sizes can add up to more than the input. Groups are reported in sorted order.

- Rule groups come from alert metadata passed in (`alert id -> rule groups`), because scored
  decisions carry no SIEM fields.
- Attack steps come from the ground-truth label (`GroundTruthLabel.attack_step`, the
  authors' `event_label` for `ait-event-v1`, the phase name for `ait-time-v1`). An optional
  `alert id -> step` mapping overrides it. Benign alerts form the group `(benign)`.
- Size bands come from an injected `model -> band` mapping; within a band, decisions of all
  configurations on models of that band are pooled.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass

from triagebench.evaluation.bootstrap import BootstrapSettings, Interval, alert_bootstrap
from triagebench.evaluation.metrics import MetricSummary, ScoredDecision, summarise

KeyFunction = Callable[[ScoredDecision], Iterable[str]]

UNKNOWN = "(unknown)"
NO_GROUP = "(none)"
BENIGN = "(benign)"


@dataclass(frozen=True, slots=True)
class BreakdownRow:
    """Metrics of one group; `intervals` only when a bootstrap was requested."""

    group: str
    summary: MetricSummary
    intervals: Mapping[str, Interval | None] | None = None

    def to_dict(self) -> dict[str, object]:
        """JSON form."""
        out: dict[str, object] = {"group": self.group, **self.summary.to_dict()}
        if self.intervals is not None:
            out["intervals"] = {
                name: None if value is None else value.to_dict()
                for name, value in self.intervals.items()
            }
        return out


def breakdown(
    decisions: Sequence[ScoredDecision],
    key: KeyFunction,
    settings: BootstrapSettings | None = None,
) -> tuple[BreakdownRow, ...]:
    """Summarise `decisions` per group of `key`, with alert-level intervals if `settings`."""
    groups: dict[str, list[ScoredDecision]] = {}
    for item in decisions:
        for name in dict.fromkeys(key(item)):
            groups.setdefault(name, []).append(item)
    return tuple(
        BreakdownRow(
            name,
            summarise(groups[name]),
            None if settings is None else alert_bootstrap(groups[name], settings),
        )
        for name in sorted(groups)
    )


def macro_average(rows: Sequence[BreakdownRow], metric: str) -> float | None:
    """Unweighted mean of `metric` over the groups where it is defined (None if none)."""
    values = [row.summary.rates()[metric] for row in rows]
    present = [value for value in values if value is not None]
    return sum(present) / len(present) if present else None


def by_scenario() -> KeyFunction:
    """Group by scenario."""
    return lambda item: (item.scenario_id,)


def by_config() -> KeyFunction:
    """Group by configuration id."""
    return lambda item: (item.config_id,)


def by_rule_group(rule_groups: Mapping[str, Sequence[str]]) -> KeyFunction:
    """Group by each of the alert's rule groups (`(none)` if empty, `(unknown)` if absent)."""

    def key(item: ScoredDecision) -> Iterable[str]:
        groups = rule_groups.get(item.alert_id)
        if groups is None:
            return (UNKNOWN,)
        return tuple(groups) or (NO_GROUP,)

    return key


def by_attack_step(steps: Mapping[str, str] | None = None) -> KeyFunction:
    """Group attacks by step (mapping first, then the label); benign alerts as `(benign)`."""
    overrides = steps or {}

    def key(item: ScoredDecision) -> Iterable[str]:
        if not item.is_attack:
            return (BENIGN,)
        return (overrides.get(item.alert_id) or item.attack_step or UNKNOWN,)

    return key


def by_size_band(bands: Mapping[str, str]) -> KeyFunction:
    """Group by the model's size band (`(unknown)` for an unmapped model)."""
    return lambda item: (bands.get(item.model, UNKNOWN),)
