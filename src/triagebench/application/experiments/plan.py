"""Which (config, alert) pairs of an experiment still need a decision (ADR 0018 resume rule).

A pair is complete when its latest stored attempt is not `retryable`. A retryable pair
(infrastructure failure) is pending again until it has `max_attempts` attempts; after that
it is "exhausted" and stays as recorded.

Run order (ADR 0021): by model (first use in the spec), so each model loads once; within a
model, alert-major: every config of that model on the first alert, then the next alert, in
the frozen alert order, with configs in spec order. Consecutive requests for one alert
share the system prompt and the alert block, which the model server can reuse from the
previous request's prompt cache, and an interrupted run leaves complete paired data (all
configs) for the alerts it finished, which is what the paired analysis needs.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

from triagebench.application.experiments.spec import Experiment
from triagebench.domain.errors import ConfigurationError
from triagebench.domain.experiment import DecisionRecord, RunConfig, latest_attempts
from triagebench.ports.experiments import AlertSetSource


@dataclass(frozen=True, slots=True)
class PendingPair:
    """One (config, alert) decision to make, as attempt number `attempt`."""

    config: RunConfig
    scenario_id: str
    alert_id: str
    attempt: int = 1


@dataclass(frozen=True, slots=True)
class ConfigStatus:
    """Progress of one config: pairs complete, pending (incl. retries) and exhausted."""

    config: RunConfig
    total: int
    complete: int
    pending: int
    retries: int
    exhausted: int


@dataclass(frozen=True, slots=True)
class WorkPlan:
    """The ordered pending pairs of an experiment and the status of every config."""

    experiment_id: str
    alert_set_hash: str
    alerts: tuple[tuple[str, str], ...]
    pending: tuple[PendingPair, ...]
    statuses: tuple[ConfigStatus, ...]

    @property
    def total_pairs(self) -> int:
        """Every (config, alert) pair of the experiment."""
        return sum(status.total for status in self.statuses)

    @property
    def complete_pairs(self) -> int:
        """Pairs that need no further attempt."""
        return self.total_pairs - len(self.pending)


def select_alerts(
    experiment: Experiment, alert_sets: AlertSetSource
) -> tuple[tuple[str, str], ...]:
    """The experiment's `(scenario, alert id)` list: the frozen order, cut at `limit`.

    Raises:
        NotFoundError: If the alert set has not been frozen yet.
        ConfigurationError: If `limit` exceeds the alert set.
    """
    alerts = alert_sets.alert_ids(experiment.alert_set)
    if experiment.limit is not None and experiment.limit > len(alerts):
        msg = f"limit {experiment.limit} exceeds the {len(alerts)} alerts of the set"
        raise ConfigurationError(msg)
    return alerts if experiment.limit is None else alerts[: experiment.limit]


def ordered_configs(configs: Sequence[RunConfig]) -> tuple[RunConfig, ...]:
    """Configs grouped by model (first-use order), spec order within a model."""
    models = dict.fromkeys(config.model for config in configs)
    return tuple(config for model in models for config in configs if config.model == model)


def plan_work(
    experiment: Experiment, alert_sets: AlertSetSource, records: Iterable[DecisionRecord]
) -> WorkPlan:
    """Compare the expansion with the stored records and list what remains, in run order.

    Raises:
        NotFoundError: If the alert set has not been frozen yet.
        ConfigurationError: If `limit` exceeds the alert set.
    """
    alerts = select_alerts(experiment, alert_sets)
    latest = {record.key: record for record in latest_attempts(records)}
    configs = ordered_configs(experiment.expand())
    by_config = {
        config.config_id: _config_pending(experiment, config, alerts, latest) for config in configs
    }
    statuses = tuple(
        _status(experiment, config, alerts, latest, len(by_config[config.config_id]))
        for config in configs
    )
    return WorkPlan(
        experiment.experiment_id,
        alert_sets.content_hash(experiment.alert_set),
        alerts,
        alert_major(configs, alerts, by_config),
        statuses,
    )


def alert_major(
    configs: Sequence[RunConfig],
    alerts: Sequence[tuple[str, str]],
    pending: Mapping[str, Sequence[PendingPair]],
) -> tuple[PendingPair, ...]:
    """Pending pairs (keyed by config id) per model block, alert by alert."""
    rank = {alert_id: index for index, (_, alert_id) in enumerate(alerts)}
    models = list(dict.fromkeys(config.model for config in configs))
    position = {config.config_id: index for index, config in enumerate(configs)}
    pairs = [pair for config in configs for pair in pending[config.config_id]]
    return tuple(
        sorted(
            pairs,
            key=lambda p: (
                models.index(p.config.model),
                rank[p.alert_id],
                position[p.config.config_id],
            ),
        )
    )


type _Latest = dict[tuple[str, str, str], DecisionRecord]


def _config_pending(
    experiment: Experiment, config: RunConfig, alerts: Sequence[tuple[str, str]], latest: _Latest
) -> list[PendingPair]:
    pending: list[PendingPair] = []
    for scenario_id, alert_id in alerts:
        record = latest.get((experiment.experiment_id, config.config_id, alert_id))
        if record is None:
            pending.append(PendingPair(config, scenario_id, alert_id))
        elif record.retryable and record.attempt < experiment.max_attempts:
            pending.append(PendingPair(config, scenario_id, alert_id, record.attempt + 1))
    return pending


def _status(
    experiment: Experiment,
    config: RunConfig,
    alerts: Sequence[tuple[str, str]],
    latest: _Latest,
    pending: int,
) -> ConfigStatus:
    found = [
        latest[key]
        for _, alert_id in alerts
        if (key := (experiment.experiment_id, config.config_id, alert_id)) in latest
    ]
    retries = sum(r.retryable and r.attempt < experiment.max_attempts for r in found)
    exhausted = sum(r.retryable and r.attempt >= experiment.max_attempts for r in found)
    return ConfigStatus(
        config=config,
        total=len(alerts),
        complete=len(alerts) - pending,
        pending=pending,
        retries=retries,
        exhausted=exhausted,
    )
