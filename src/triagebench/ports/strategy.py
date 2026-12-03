"""Port for triage strategies (LLM agents and classical baselines alike)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

from triagebench.domain.alert import Alert
from triagebench.domain.investigation import TimeHorizon
from triagebench.domain.triage import TriageOutcome
from triagebench.ports.ledger import LedgerWriter


@dataclass(frozen=True, slots=True)
class RunContext:
    """Per-run collaborators: the run id, the run's ledger and the time horizon."""

    run_id: str
    ledger: LedgerWriter
    horizon: TimeHorizon = field(default_factory=TimeHorizon)


class TriageStrategy(Protocol):
    """Decides DISMISS or ESCALATE for one alert and records its steps in the ledger."""

    @property
    def name(self) -> str:
        """Strategy name as configured (for example `react`)."""
        ...

    @property
    def model(self) -> str:
        """Model id, or a classifier/model hash for classical baselines."""
        ...

    def triage(self, alert: Alert, context: RunContext) -> TriageOutcome:
        """Return the outcome for `alert`; never raises for model or tool failures."""
        ...
