"""Entity value objects: IP addresses, hosts, users and processes."""

from __future__ import annotations

import ipaddress
import re
from dataclasses import dataclass

from triagebench.domain.errors import InvariantViolationError

_HOST_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,252}$")


def _require_text(value: str, *, field: str) -> str:
    stripped = value.strip()
    if not stripped:
        msg = f"{field} must be a non-empty string"
        raise InvariantViolationError(msg)
    return stripped


@dataclass(frozen=True, slots=True)
class IpAddress:
    """A validated IPv4 or IPv6 address in canonical text form."""

    value: str

    def __post_init__(self) -> None:
        """Validate and canonicalise the address."""
        try:
            parsed = ipaddress.ip_address(self.value.strip())
        except ValueError as exc:
            msg = f"invalid IP address: {self.value!r}"
            raise InvariantViolationError(msg) from exc
        object.__setattr__(self, "value", str(parsed))

    @property
    def version(self) -> int:
        """IP version, 4 or 6."""
        return ipaddress.ip_address(self.value).version

    @property
    def is_private(self) -> bool:
        """True for RFC 1918, loopback and other non-global ranges."""
        return ipaddress.ip_address(self.value).is_private

    def __str__(self) -> str:
        """Return the canonical address text."""
        return self.value


@dataclass(frozen=True, slots=True)
class Host:
    """A monitored machine, identified by its inventory name."""

    name: str
    ip: IpAddress | None = None

    def __post_init__(self) -> None:
        """Validate the host name."""
        name = _require_text(self.name, field="Host.name")
        if not _HOST_NAME.fullmatch(name):
            msg = f"invalid host name: {self.name!r}"
            raise InvariantViolationError(msg)
        object.__setattr__(self, "name", name)

    def __str__(self) -> str:
        """Return the host name."""
        return self.name


@dataclass(frozen=True, slots=True)
class User:
    """An account name as it appears in logs."""

    name: str

    def __post_init__(self) -> None:
        """Validate the user name."""
        object.__setattr__(self, "name", _require_text(self.name, field="User.name"))


@dataclass(frozen=True, slots=True)
class Process:
    """A process by name and optional PID."""

    name: str
    pid: int | None = None

    def __post_init__(self) -> None:
        """Validate name and PID."""
        object.__setattr__(self, "name", _require_text(self.name, field="Process.name"))
        if self.pid is not None and self.pid < 0:
            msg = f"Process.pid must be >= 0, got {self.pid}"
            raise InvariantViolationError(msg)
