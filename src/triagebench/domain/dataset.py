"""Downloadable dataset artifacts."""

from __future__ import annotations

import re
from dataclasses import dataclass

from triagebench.domain.errors import InvariantViolationError

_MD5 = re.compile(r"^[0-9a-f]{32}$")


@dataclass(frozen=True, slots=True)
class DatasetArtifact:
    """A remote file with its verified size and MD5 checksum."""

    name: str
    url: str
    size_bytes: int
    md5: str

    def __post_init__(self) -> None:
        """Validate the URL scheme, size and checksum format."""
        if not self.name.strip():
            raise InvariantViolationError("DatasetArtifact.name must be non-empty")
        if not self.url.startswith("https://"):
            msg = f"artifact {self.name} must be fetched over https, got {self.url!r}"
            raise InvariantViolationError(msg)
        if self.size_bytes <= 0:
            msg = f"artifact {self.name} size must be positive, got {self.size_bytes}"
            raise InvariantViolationError(msg)
        if not _MD5.fullmatch(self.md5):
            msg = f"artifact {self.name} md5 must be 32 lowercase hex characters"
            raise InvariantViolationError(msg)
