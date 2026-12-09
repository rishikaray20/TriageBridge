"""Use case: `tb env doctor`, the preconditions for timed LLM runs (ADR 0024).

Memory starvation on the reference laptop made model weights page out, inflated latency
three to ten times and pushed an alert past its wall-time budget, which forces ESCALATE and
makes a strategy look safer than it is. Every LLM strategy has a wall-time budget, so every
run with an LLM configuration is a timed run: the runner refuses it while the doctor
reports a failure, unless the operator passes `--force`.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from triagebench.domain.experiment import AlertSet
from triagebench.ports.system import CheckState, DoctorCheck, DoctorProbe


@dataclass(frozen=True, slots=True)
class DoctorReport:
    """Every doctor finding; the environment passes when nothing failed."""

    checks: tuple[DoctorCheck, ...]

    @property
    def passed(self) -> bool:
        """True if no check failed (warnings are allowed)."""
        return all(check.state is not CheckState.FAIL for check in self.checks)

    @property
    def failures(self) -> tuple[DoctorCheck, ...]:
        """The failed checks, with their fix hints."""
        return tuple(check for check in self.checks if check.state is CheckState.FAIL)


class EnvironmentDoctor:
    """Runs every doctor probe in order."""

    def __init__(self, probes: Sequence[DoctorProbe]) -> None:
        """Wire the probes (memory, VM cap, OpenSearch, Ollama)."""
        self._probes = probes

    def diagnose(self) -> DoctorReport:
        """Run all probes and return the combined report."""
        return DoctorReport(tuple(probe.check() for probe in self._probes))


def needs_healthy_environment(
    alert_set: AlertSet, models: Iterable[str], chat_models: Iterable[str]
) -> bool:
    """True for a test-sample run or a run that uses any configured chat model.

    Model-free baselines (model `none`, `severity-k<k>`, ...) are not timed and may run on a
    busy machine; anything that calls an LLM has a wall-time budget.
    """
    if alert_set is AlertSet.TEST_SAMPLE:
        return True
    return bool(set(models) & set(chat_models))
