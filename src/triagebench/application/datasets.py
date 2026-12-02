"""Use case: download a scenario's dataset artifacts within a size budget."""

from __future__ import annotations

from collections.abc import Sequence

from triagebench.domain.errors import TriageBenchError
from triagebench.ports.datasets import DatasetProvider, FetchReport

GIGABYTE = 1_000_000_000


class DownloadBudgetExceededError(TriageBenchError):
    """A download would exceed the configured size budget without explicit approval."""


class DatasetDownloadService:
    """Downloads scenarios, refusing large downloads unless explicitly approved."""

    def __init__(self, provider: DatasetProvider, budget_bytes: int) -> None:
        """Wire the provider and the per-run budget (prompt: ask before > 10 GB)."""
        self._provider = provider
        self._budget_bytes = budget_bytes

    def plan_bytes(self, scenario_names: Sequence[str]) -> int:
        """Bytes still to download for all `scenario_names` (shared artifacts counted once)."""
        unique = {
            artifact.name: artifact
            for name in scenario_names
            for artifact in self._provider.artifacts_for(name)
        }
        return sum(self._provider.missing_bytes(artifact) for artifact in unique.values())

    def download(
        self, scenario_names: Sequence[str], *, allow_over_budget: bool = False
    ) -> list[FetchReport]:
        """Fetch every scenario in order.

        Raises:
            DownloadBudgetExceededError: If the planned bytes exceed the budget and
                `allow_over_budget` is False.
        """
        planned = self.plan_bytes(scenario_names)
        if planned > self._budget_bytes and not allow_over_budget:
            msg = (
                f"planned download is {planned / GIGABYTE:.1f} GB, above the "
                f"{self._budget_bytes / GIGABYTE:.1f} GB budget; pass --allow-large to proceed"
            )
            raise DownloadBudgetExceededError(msg)
        reports: list[FetchReport] = []
        for name in scenario_names:
            reports.extend(self._provider.fetch(name))
        return reports
