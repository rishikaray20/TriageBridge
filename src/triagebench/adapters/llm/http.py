"""JSON over HTTP with timeouts and bounded exponential backoff.

Retries connect errors, timeouts, other transport errors and 5xx responses; never 4xx.
Library exceptions become `ExternalServiceError`. Request and response bodies are never
logged; secrets passed in `redact` are removed from every error message.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

import httpx
import structlog

from triagebench.adapters.llm.base import RetryPolicy, Timing
from triagebench.domain.errors import ExternalServiceError

_MAX_ERROR_BODY_CHARS = 300
_SERVER_ERROR = 500
_CLIENT_ERROR = 400


class _RetryableError(Exception):
    """Internal marker for a failed attempt that may be retried."""


class JsonHttp:
    """POST/GET JSON against one base URL, retrying transient failures."""

    def __init__(
        self,
        client: httpx.Client,
        policy: RetryPolicy,
        component: str,
        timing: Timing | None = None,
    ) -> None:
        """Wrap an httpx client whose `base_url` points at the backend.

        Args:
            client: The HTTP client (tests pass one built on `httpx.MockTransport`).
            policy: Timeout and retry settings.
            component: Logger component name, for example `llm-ollama`.
            timing: Injected sleep and monotonic clock.
        """
        self._client = client
        self._policy = policy
        self._timing = timing or Timing()
        self._log = structlog.get_logger(component=component)
        self._component = component

    def __repr__(self) -> str:
        """Show the backend URL only (never headers)."""
        return f"JsonHttp(base_url={self.base_url!r})"

    @property
    def base_url(self) -> str:
        """The backend's base URL."""
        return str(self._client.base_url)

    def close(self) -> None:
        """Close the underlying client."""
        self._client.close()

    def request(
        self,
        method: str,
        path: str,
        body: Mapping[str, object] | None = None,
        headers: Mapping[str, str] | None = None,
        redact: Sequence[str] = (),
    ) -> tuple[object, float]:
        """Send a request and return `(decoded JSON, latency of the successful attempt)`.

        Raises:
            ExternalServiceError: On a 4xx, an undecodable body, or when retries are exhausted.
        """
        attempts = self._policy.max_retries + 1
        last_reason = ""
        for attempt in range(attempts):
            if attempt:
                delay = self._policy.delay(attempt - 1)
                self._log.warning(
                    "llm_request_retry", path=path, attempt=attempt + 1, delay_seconds=delay
                )
                self._timing.sleep(delay)
            try:
                return self._attempt(method, path, body, headers, redact)
            except _RetryableError as error:
                last_reason = str(error)
        msg = f"{self._component}: {method} {path} failed after {attempts} attempts: {last_reason}"
        raise ExternalServiceError(msg)

    def _attempt(
        self,
        method: str,
        path: str,
        body: Mapping[str, object] | None,
        headers: Mapping[str, str] | None,
        redact: Sequence[str],
    ) -> tuple[object, float]:
        started = self._timing.clock()
        try:
            response = self._client.request(
                method, path, json=body, headers=headers, timeout=self._policy.timeout_seconds
            )
        except httpx.ReadTimeout as error:
            # The server is still working on this request; a retry would queue a duplicate
            # behind it on a single-request server such as Ollama, so give up at once.
            reason = _redact(f"{type(error).__name__}: {error}", redact)
            msg = f"{self._component}: {method} {path} timed out (not retried): {reason}"
            raise ExternalServiceError(msg) from None
        except httpx.TransportError as error:
            reason = _redact(f"{type(error).__name__}: {error}", redact)
            raise _RetryableError(reason) from None
        latency = max(0.0, self._timing.clock() - started)
        self._check_status(method, path, response, redact)
        try:
            return response.json(), latency
        except ValueError:
            msg = f"{self._component}: {method} {path} returned a body that is not JSON"
            raise ExternalServiceError(msg) from None

    def _check_status(
        self, method: str, path: str, response: httpx.Response, redact: Sequence[str]
    ) -> None:
        status = response.status_code
        if status < _CLIENT_ERROR:
            return
        snippet = _redact(response.text[:_MAX_ERROR_BODY_CHARS], redact)
        if status >= _SERVER_ERROR:
            raise _RetryableError(f"HTTP {status}: {snippet}")
        msg = f"{self._component}: {method} {path} rejected with HTTP {status}: {snippet}"
        raise ExternalServiceError(msg)


def _redact(text: str, secrets: Sequence[str]) -> str:
    for secret in secrets:
        if secret:
            text = text.replace(secret, "***")
    return text
