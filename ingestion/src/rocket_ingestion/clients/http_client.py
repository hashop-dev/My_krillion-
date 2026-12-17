"""Polite, rate-limited HTTP client wrapping httpx with Retry-After & jittered backoff."""

from __future__ import annotations

import logging
import random
import time
from collections.abc import Callable
from email.utils import parsedate_to_datetime
from typing import Any, Self

import httpx


class HttpClientError(RuntimeError):
    """Raised when an HTTP request fails after exhausting retries or on non-retryable status."""


def parse_retry_after(header_value: str | None) -> float | None:
    """Parses HTTP Retry-After header (seconds or HTTP-date) into delay seconds."""
    if not header_value:
        return None
    stripped = header_value.strip()
    if stripped.isdigit():
        return max(0.0, float(stripped))
    try:
        target_dt = parsedate_to_datetime(stripped)
        if target_dt.tzinfo is None:
            return None
        delay = target_dt.timestamp() - time.time()
        return max(0.0, delay)
    except (ValueError, TypeError):
        return None


class RateLimitedHttpClient:
    """
    Sequential HTTP client enforcing:
    - Mandatory descriptive User-Agent
    - Minimum interval rate limiting between requests
    - Retries on HTTP 429, 5xx, timeouts, and network errors
    - Retry-After support and exponential backoff with jitter
    """

    def __init__(
        self,
        *,
        user_agent: str,
        timeout_seconds: float = 30.0,
        max_retries: int = 4,
        min_interval_seconds: float = 1.0,
        backoff_base_seconds: float = 1.0,
        transport: httpx.BaseTransport | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
        clock_fn: Callable[[], float] = time.monotonic,
        logger: logging.Logger | None = None,
    ) -> None:
        cleaned_ua = user_agent.strip()
        if len(cleaned_ua) < 10 or "python-httpx" in cleaned_ua.lower():
            raise ValueError("A descriptive Wikimedia-compliant User-Agent is required")

        self.max_retries = max_retries
        self.min_interval_seconds = min_interval_seconds
        self.backoff_base_seconds = backoff_base_seconds
        self._sleep = sleep_fn
        self._clock = clock_fn
        self._last_request_at: float | None = None
        self._logger = logger or logging.getLogger("rocket_ingestion.http")
        self._client = httpx.Client(
            timeout=httpx.Timeout(timeout_seconds),
            headers={"User-Agent": cleaned_ua},
            transport=transport,
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def _wait_for_rate_limit(self) -> None:
        if self.min_interval_seconds <= 0 or self._last_request_at is None:
            return
        elapsed = self._clock() - self._last_request_at
        remaining = self.min_interval_seconds - elapsed
        if remaining > 0:
            self._sleep(remaining)

    def _compute_backoff(self, attempt: int, retry_after_header: str | None) -> float:
        retry_after = parse_retry_after(retry_after_header)
        if retry_after is not None:
            return retry_after
        exponential = self.backoff_base_seconds * (2**attempt)
        jitter = random.uniform(0.0, max(0.1, exponential * 0.25))
        return float(exponential + jitter)

    def get_json(
        self,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """Executes a GET request expecting a JSON object, with rate limiting and retries."""
        last_error: Exception | None = None

        for attempt in range(self.max_retries + 1):
            self._wait_for_rate_limit()
            self._last_request_at = self._clock()

            try:
                response = self._client.get(url, params=params, headers=headers)
            except (httpx.TimeoutException, httpx.NetworkError) as exc:
                last_error = exc
                if attempt >= self.max_retries:
                    break
                delay = self._compute_backoff(attempt, None)
                self._logger.warning(
                    "HTTP transport error; retrying",
                    extra={
                        "extra_fields": {
                            "url": url,
                            "attempt": attempt + 1,
                            "delay_seconds": round(delay, 3),
                            "error_type": type(exc).__name__,
                        }
                    },
                )
                self._sleep(delay)
                continue

            status = response.status_code
            if status == 429 or 500 <= status < 600:
                last_error = HttpClientError(f"HTTP {status} from {url}")
                if attempt >= self.max_retries:
                    break
                delay = self._compute_backoff(attempt, response.headers.get("Retry-After"))
                self._logger.warning(
                    "Retryable HTTP status received",
                    extra={
                        "extra_fields": {
                            "url": url,
                            "status": status,
                            "attempt": attempt + 1,
                            "delay_seconds": round(delay, 3),
                        }
                    },
                )
                self._sleep(delay)
                continue

            if status >= 400:
                raise HttpClientError(f"Non-retryable HTTP {status} from {url}: {response.text[:200]}")

            try:
                parsed = response.json()
            except ValueError as exc:
                raise HttpClientError(f"Malformed JSON response from {url}: {exc}") from exc

            if not isinstance(parsed, dict):
                raise HttpClientError(f"Expected JSON object from {url}, got {type(parsed).__name__}")
            return parsed

        raise HttpClientError(f"Request to {url} failed after {self.max_retries + 1} attempts: {last_error}")
