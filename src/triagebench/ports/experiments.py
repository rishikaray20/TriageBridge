"""Ports for Phase 3 experiments: results store, environment probe, alert sets (ADR 0018)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Protocol

from triagebench.domain.experiment import (
    AlertSet,
    DecisionRecord,
    EnvironmentCapture,
    RunConfig,
)
from triagebench.ports.strategy import TriageStrategy


class ResultsStore(Protocol):
    """Append-only store of decision records and environment captures (one row each)."""

    def append(self, record: DecisionRecord) -> None:
        """Store one record (a rerun of a key is a new attempt, never an update)."""
        ...

    def records(self, experiment_id: str) -> tuple[DecisionRecord, ...]:
        """Every stored attempt of an experiment, oldest first."""
        ...

    def experiments(self) -> tuple[str, ...]:
        """Ids of experiments with at least one record or capture, sorted."""
        ...

    def save_environment(
        self, experiment_id: str, run_id: str, capture: EnvironmentCapture
    ) -> None:
        """Store the environment of one runner invocation."""
        ...

    def environments(self, experiment_id: str) -> tuple[EnvironmentCapture, ...]:
        """Environment captures of an experiment, oldest first."""
        ...

    def environments_by_run(self, experiment_id: str) -> Mapping[str, EnvironmentCapture]:
        """Captures of an experiment keyed by runner invocation id (the last one wins)."""
        ...


class EnvironmentProbe(Protocol):
    """Captures git, lock-file, model, prompt, config, split and hardware facts."""

    def capture(self, models: Sequence[str]) -> EnvironmentCapture:
        """Capture the environment for a run using `models`."""
        ...


class AlertSetSource(Protocol):
    """Frozen, ordered alert lists. Holds ids and scenarios only, never labels."""

    def alert_ids(self, alert_set: AlertSet) -> tuple[tuple[str, str], ...]:
        """`(scenario_id, alert_id)` pairs in the frozen run order.

        Raises:
            NotFoundError: If the alert set has not been frozen yet.
        """
        ...

    def content_hash(self, alert_set: AlertSet) -> str:
        """SHA-256 of the frozen list (recorded with every run)."""
        ...


class StrategyBuilder(Protocol):
    """Builds a strategy variant; `flags` are experiment-wide switches (ADR 0018)."""

    def build(self, config: RunConfig, flags: Mapping[str, object]) -> TriageStrategy:
        """Build `config.strategy` for `config.model` as the variant `config.label`.

        Applies `config.overrides`; for LLM strategies also a non-default `config.seed`
        (0 keeps the strategy's own seeds) and a non-null `config.temperature`.

        Raises:
            ConfigurationError: If the strategy, an override or a flag is invalid.
        """
        ...
