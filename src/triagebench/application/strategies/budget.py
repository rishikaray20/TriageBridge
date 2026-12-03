"""Per-alert budgets: tool steps, tokens and wall time (small CPU models are slow)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from triagebench.domain.errors import InvariantViolationError


@dataclass(frozen=True, slots=True)
class Budget:
    """Limits for one alert.

    `max_steps` bounds tool calls per investigation loop; `max_tokens` (prompt plus
    completion, summed over every model call) and `max_seconds` bound the whole alert.
    """

    max_steps: int = 8
    max_tokens: int = 60_000
    max_seconds: float = 1800.0

    def __post_init__(self) -> None:
        """All limits must be positive."""
        if self.max_steps <= 0 or self.max_tokens <= 0 or self.max_seconds <= 0:
            raise InvariantViolationError("budget limits must be positive")


class BudgetGuard:
    """Tracks token use and elapsed time for one alert against a `Budget`."""

    def __init__(self, budget: Budget, clock: Callable[[], float]) -> None:
        """Start the wall clock now (`clock` is monotonic seconds)."""
        self._budget = budget
        self._clock = clock
        self._started = clock()
        self._tokens = 0

    @property
    def budget(self) -> Budget:
        """The limits."""
        return self._budget

    @property
    def elapsed(self) -> float:
        """Seconds since the guard started."""
        return max(0.0, self._clock() - self._started)

    @property
    def tokens(self) -> int:
        """Tokens used so far."""
        return self._tokens

    def add_tokens(self, count: int) -> None:
        """Account for one model call."""
        self._tokens += max(0, count)

    def exhausted(self) -> str:
        """Why the token or wall budget is exhausted, or "" if neither is."""
        if self._tokens >= self._budget.max_tokens:
            return f"token budget exhausted ({self._tokens} >= {self._budget.max_tokens})"
        elapsed = self.elapsed
        if elapsed >= self._budget.max_seconds:
            return f"wall-time budget exhausted ({elapsed:.1f}s >= {self._budget.max_seconds}s)"
        return ""
