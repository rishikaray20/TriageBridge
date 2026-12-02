"""The project's exception hierarchy.

Every exception raised on purpose by TriageBench derives from `TriageBenchError`, so callers
can catch project errors without catching programming errors.
"""


class TriageBenchError(Exception):
    """Base class for all deliberate TriageBench errors."""


class InvariantViolationError(TriageBenchError, ValueError):
    """A domain object was given values that break one of its invariants."""


class ConfigurationError(TriageBenchError):
    """Configuration is missing, malformed or inconsistent."""


class IntegrityError(TriageBenchError):
    """Data failed a verification step (checksum, alignment, frozen hash, leakage check)."""


class NotFoundError(TriageBenchError):
    """A requested scenario, file, index or record does not exist."""


class ExternalServiceError(TriageBenchError):
    """An external dependency (OpenSearch, Docker, network) failed or is unreachable."""
