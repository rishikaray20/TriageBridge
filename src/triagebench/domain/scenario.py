"""Attack scenarios: a named, time-bounded simulation of one enterprise network."""

from __future__ import annotations

import re
from dataclasses import dataclass

from triagebench.domain.entities import Host
from triagebench.domain.errors import InvariantViolationError
from triagebench.domain.time import TimeWindow

_SCENARIO_NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")


def validate_scenario_name(name: str) -> str:
    """Return `name` if it is a valid scenario id.

    Scenario ids become part of index names, so they are restricted to lowercase letters,
    digits, `_` and `-`.

    Raises:
        InvariantViolationError: If the name is not allowed.
    """
    if not _SCENARIO_NAME.fullmatch(name):
        msg = f"invalid scenario name {name!r}: use lowercase letters, digits, '_' or '-'"
        raise InvariantViolationError(msg)
    return name


@dataclass(frozen=True, slots=True)
class Scenario:
    """One dataset scenario: its id, simulation window and monitored hosts."""

    name: str
    window: TimeWindow
    hosts: tuple[Host, ...] = ()
    description: str = ""

    def __post_init__(self) -> None:
        """Validate the name and host uniqueness."""
        validate_scenario_name(self.name)
        names = [host.name for host in self.hosts]
        if len(names) != len(set(names)):
            msg = f"scenario {self.name} lists a host more than once"
            raise InvariantViolationError(msg)

    def host_by_ip(self, ip: str) -> Host | None:
        """Return the host whose inventory IP equals `ip`, if any."""
        for host in self.hosts:
            if host.ip is not None and host.ip.value == ip:
                return host
        return None

    def host_named(self, name: str) -> Host | None:
        """Return the host called `name`, if any."""
        for host in self.hosts:
            if host.name == name:
                return host
        return None
