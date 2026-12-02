"""Use cases for the local lab stack."""

from __future__ import annotations

from dataclasses import dataclass

from triagebench.ports.system import LabController, ServiceHealth


@dataclass(frozen=True, slots=True)
class LabStatus:
    """Health of the lab's services."""

    services: tuple[ServiceHealth, ...]

    @property
    def healthy(self) -> bool:
        """True if there is at least one service and all are healthy."""
        return bool(self.services) and all(service.healthy for service in self.services)


class LabService:
    """Starts, stops and reports on the lab through a `LabController`."""

    def __init__(self, controller: LabController) -> None:
        """Wire the controller."""
        self._controller = controller

    def up(self, *, with_dashboards: bool = False) -> LabStatus:
        """Start the lab and return its status."""
        self._controller.up(with_dashboards=with_dashboards)
        return self.status()

    def down(self) -> None:
        """Stop the lab; data volumes are kept."""
        self._controller.down()

    def status(self) -> LabStatus:
        """Return the current health of every service."""
        return LabStatus(self._controller.status())
