"""Provenance: where a record came from, down to the line."""

from __future__ import annotations

from dataclasses import dataclass

from triagebench.domain.errors import InvariantViolationError


@dataclass(frozen=True, slots=True)
class Provenance:
    """The dataset file and 1-based line a record was read from."""

    dataset: str
    dataset_version: str
    file: str
    line_number: int

    def __post_init__(self) -> None:
        """Validate non-empty names and a positive line number."""
        for field_name in ("dataset", "dataset_version", "file"):
            if not getattr(self, field_name).strip():
                msg = f"Provenance.{field_name} must be non-empty"
                raise InvariantViolationError(msg)
        if self.line_number < 1:
            msg = f"Provenance.line_number must be >= 1, got {self.line_number}"
            raise InvariantViolationError(msg)
