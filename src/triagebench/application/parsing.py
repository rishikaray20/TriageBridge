"""The parser registry: maps log file paths to parsers (open for extension, ADR 0001)."""

from __future__ import annotations

from dataclasses import dataclass
from fnmatch import fnmatchcase

from triagebench.domain.errors import ConfigurationError
from triagebench.ports.telemetry import LogParser


@dataclass(frozen=True, slots=True)
class _Registration:
    pattern: str
    parser: LogParser


class ParserRegistry:
    """Ordered list of `(glob pattern, parser)` pairs; the first matching pattern wins.

    Patterns are matched case-sensitively against the log file's path relative to its host's
    log directory, e.g. `apache2/*-access.log*`. Adding a log type means registering a new
    parser; no existing class changes.
    """

    def __init__(self) -> None:
        """Create an empty registry."""
        self._registrations: list[_Registration] = []

    def register(self, pattern: str, parser: LogParser) -> None:
        """Add a parser for files matching `pattern`.

        Raises:
            ConfigurationError: If the same pattern is registered twice.
        """
        if any(item.pattern == pattern for item in self._registrations):
            msg = f"parser pattern registered twice: {pattern}"
            raise ConfigurationError(msg)
        self._registrations.append(_Registration(pattern, parser))

    def resolve(self, log_path: str) -> LogParser | None:
        """Return the parser for `log_path`, or None if no pattern matches."""
        for item in self._registrations:
            if fnmatchcase(log_path, item.pattern):
                return item.parser
        return None

    @property
    def patterns(self) -> tuple[str, ...]:
        """Registered patterns in match order."""
        return tuple(item.pattern for item in self._registrations)
