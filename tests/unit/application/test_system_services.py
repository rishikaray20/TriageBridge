from __future__ import annotations

import pytest

from tests.fakes import FakeDatasetProvider, FakeLabController, FakeProbe
from triagebench.application.datasets import DatasetDownloadService, DownloadBudgetExceededError
from triagebench.application.environment import EnvironmentCheckService
from triagebench.application.lab import LabService
from triagebench.domain.dataset import DatasetArtifact
from triagebench.ports.system import ServiceHealth, ToolStatus

pytestmark = pytest.mark.unit


def artifact(name: str, size: int) -> DatasetArtifact:
    return DatasetArtifact(name, f"https://example.org/{name}", size, "0" * 32)


SHARED = artifact("shared.zip", 100)
PROVIDER_ARTIFACTS = {"a": [SHARED, artifact("a.zip", 500)], "b": [SHARED, artifact("b.zip", 700)]}


class TestDownloads:
    def provider(self) -> FakeDatasetProvider:
        return FakeDatasetProvider(
            PROVIDER_ARTIFACTS, {"shared.zip": 100, "a.zip": 500, "b.zip": 700}
        )

    def test_shared_artifacts_are_counted_once(self) -> None:
        assert DatasetDownloadService(self.provider(), 10_000).plan_bytes(["a", "b"]) == 1300

    def test_refuses_over_budget_unless_allowed(self) -> None:
        provider = self.provider()
        service = DatasetDownloadService(provider, 1000)
        with pytest.raises(DownloadBudgetExceededError, match="budget"):
            service.download(["a", "b"])
        assert provider.fetched == []
        reports = service.download(["a", "b"], allow_over_budget=True)
        assert provider.fetched == ["a", "b"]
        assert len(reports) == 4

    def test_already_downloaded_costs_nothing(self) -> None:
        provider = FakeDatasetProvider(PROVIDER_ARTIFACTS, {})
        assert DatasetDownloadService(provider, 0).download(["a"])[0].artifact == SHARED


def test_environment_report() -> None:
    probes = [
        FakeProbe(ToolStatus("git", True, "2.51")),
        FakeProbe(ToolStatus("uv", False, hint="install uv")),
    ]
    report = EnvironmentCheckService(probes).check()
    assert not report.all_found
    assert [tool.name for tool in report.missing] == ["uv"]


class TestLab:
    def test_up_down_status(self) -> None:
        controller = FakeLabController((ServiceHealth("opensearch", True),))
        lab = LabService(controller)
        assert lab.up(with_dashboards=True).healthy
        lab.down()
        assert controller.calls == ["up:True", "down"]

    def test_no_services_is_not_healthy(self) -> None:
        assert not LabService(FakeLabController(())).status().healthy
        assert not LabService(FakeLabController((ServiceHealth("x", False),))).status().healthy
