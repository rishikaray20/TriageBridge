"""Telemetry queries and their results.

`QueryResult` is the core of the research contribution: an empty result must state whether
the data source was covering the queried host and window. The constructor enforces this, and
the factory methods are the intended way to build results.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from triagebench.domain.coverage import CoverageReport
from triagebench.domain.errors import InvariantViolationError
from triagebench.domain.scenario import validate_scenario_name
from triagebench.domain.telemetry import EventDataset, FieldValue, TelemetryEvent
from triagebench.domain.time import TimeWindow

MAX_QUERY_LIMIT = 1000


class QueryStatus(StrEnum):
    """Outcome of a telemetry query."""

    HIT = "hit"
    EMPTY_WITH_COVERAGE = "empty_with_coverage"
    EMPTY_NO_COVERAGE = "empty_no_coverage"
    UNSUPPORTED = "unsupported"
    ERROR = "error"

    @property
    def is_empty(self) -> bool:
        """True for both empty statuses."""
        return self in {QueryStatus.EMPTY_WITH_COVERAGE, QueryStatus.EMPTY_NO_COVERAGE}


@dataclass(frozen=True, slots=True)
class FieldFilter:
    """Exact-match filter on one telemetry field."""

    field: str
    value: FieldValue

    def __post_init__(self) -> None:
        """Require a field name."""
        if not self.field.strip():
            raise InvariantViolationError("FieldFilter.field must be non-empty")


@dataclass(frozen=True, slots=True)
class TelemetryQuerySpec:
    """What to search for: scenario, window, sources, host, field filters and message text.

    `text` is a full-text match on the event message (all terms must match). `filters` must
    all match; `any_of`, if given, adds one group of which at least one filter must match
    (e.g. `source.ip` OR `destination.ip`). Rows are returned in time order, oldest first
    unless `newest_first`.
    """

    scenario_id: str
    window: TimeWindow
    sources: tuple[EventDataset, ...]
    filters: tuple[FieldFilter, ...] = ()
    host: str | None = None
    limit: int = 100
    text: str | None = None
    newest_first: bool = False
    any_of: tuple[FieldFilter, ...] = ()

    def __post_init__(self) -> None:
        """Validate scenario, sources, limit, text and the `any_of` group."""
        validate_scenario_name(self.scenario_id)
        if not self.sources:
            raise InvariantViolationError("a telemetry query must name at least one source")
        if not 1 <= self.limit <= MAX_QUERY_LIMIT:
            msg = f"limit must be in 1..{MAX_QUERY_LIMIT}, got {self.limit}"
            raise InvariantViolationError(msg)
        if self.text is not None and not self.text.strip():
            raise InvariantViolationError("text must be None or non-empty")
        object.__setattr__(self, "any_of", tuple(self.any_of))
        if len(set(self.any_of)) != len(self.any_of):
            raise InvariantViolationError("any_of must not repeat a filter")


@dataclass(frozen=True, slots=True)
class QueryResult:
    """Result of a telemetry query, with its status, rows, coverage and an echo of the query."""

    status: QueryStatus
    query: TelemetryQuerySpec
    rows: tuple[TelemetryEvent, ...] = ()
    row_count: int = 0
    truncated: bool = False
    coverage: CoverageReport | None = None
    detail: str = ""

    def __post_init__(self) -> None:
        """Enforce the status-specific invariants."""
        if self.row_count < len(self.rows):
            raise InvariantViolationError("row_count cannot be smaller than the rows returned")
        if self.truncated != (self.row_count > len(self.rows)):
            raise InvariantViolationError("truncated must be True exactly when rows < row_count")
        if self.status is QueryStatus.HIT:
            self._check_hit()
        elif self.status.is_empty:
            self._check_empty()
        else:
            self._check_failure()

    def _check_hit(self) -> None:
        if not self.rows:
            raise InvariantViolationError("a HIT result must contain rows")

    def _check_empty(self) -> None:
        if self.rows or self.row_count:
            raise InvariantViolationError("an EMPTY result cannot contain rows")
        if self.coverage is None:
            raise InvariantViolationError("an EMPTY result must state its data coverage")
        expected = (
            QueryStatus.EMPTY_WITH_COVERAGE
            if self.coverage.is_complete
            else QueryStatus.EMPTY_NO_COVERAGE
        )
        if self.status is not expected:
            msg = f"coverage complete={self.coverage.is_complete} requires status {expected}"
            raise InvariantViolationError(msg)

    def _check_failure(self) -> None:
        if self.rows or self.row_count:
            msg = f"a {self.status} result cannot contain rows"
            raise InvariantViolationError(msg)
        if not self.detail.strip():
            msg = f"a {self.status} result must explain why in `detail`"
            raise InvariantViolationError(msg)

    @classmethod
    def hit(
        cls, query: TelemetryQuerySpec, rows: tuple[TelemetryEvent, ...], row_count: int
    ) -> QueryResult:
        """Build a result with matching events; `row_count` is the total number of matches."""
        return cls(
            status=QueryStatus.HIT,
            query=query,
            rows=rows,
            row_count=row_count,
            truncated=row_count > len(rows),
        )

    @classmethod
    def empty(cls, query: TelemetryQuerySpec, coverage: CoverageReport) -> QueryResult:
        """Build an empty result; its status is derived from `coverage`."""
        status = (
            QueryStatus.EMPTY_WITH_COVERAGE
            if coverage.is_complete
            else QueryStatus.EMPTY_NO_COVERAGE
        )
        return cls(status=status, query=query, coverage=coverage)

    @classmethod
    def unsupported(cls, query: TelemetryQuerySpec, reason: str) -> QueryResult:
        """Build a result for a query the backend cannot answer (e.g. unknown field)."""
        return cls(status=QueryStatus.UNSUPPORTED, query=query, detail=reason)

    @classmethod
    def error(cls, query: TelemetryQuerySpec, message: str) -> QueryResult:
        """Build a result for a query that failed."""
        return cls(status=QueryStatus.ERROR, query=query, detail=message)


@dataclass(frozen=True, slots=True)
class FieldCount:
    """Number of matching events with one value of the counted field."""

    value: str
    count: int


@dataclass(frozen=True, slots=True)
class CountResult:
    """Events matching a query, counted by the values of one field (top values only).

    Follows the same status rules as `QueryResult`: a HIT has buckets, an EMPTY result states
    its coverage, UNSUPPORTED and ERROR explain themselves in `detail`.
    """

    status: QueryStatus
    query: TelemetryQuerySpec
    field: str
    buckets: tuple[FieldCount, ...] = ()
    total: int = 0
    coverage: CoverageReport | None = None
    detail: str = ""

    def __post_init__(self) -> None:
        """Enforce the status-specific invariants."""
        if self.status is QueryStatus.HIT:
            if self.total <= 0:
                raise InvariantViolationError("a HIT count result must count events")
        elif self.status.is_empty:
            if self.total or self.buckets:
                raise InvariantViolationError("an EMPTY count result cannot count events")
            if self.coverage is None or self.coverage.is_complete != (
                self.status is QueryStatus.EMPTY_WITH_COVERAGE
            ):
                raise InvariantViolationError("an EMPTY count result needs matching coverage")
        elif self.total or self.buckets or not self.detail.strip():
            msg = f"a {self.status} count result has no counts and must explain why"
            raise InvariantViolationError(msg)
