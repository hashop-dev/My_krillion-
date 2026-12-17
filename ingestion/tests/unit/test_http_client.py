from __future__ import annotations

import httpx
import pytest

from rocket_ingestion.clients.http_client import HttpClientError, RateLimitedHttpClient


def test_rejects_missing_or_default_user_agent() -> None:
    with pytest.raises(ValueError, match="User-Agent"):
        RateLimitedHttpClient(user_agent="python-httpx/0.28.1")
    with pytest.raises(ValueError, match="User-Agent"):
        RateLimitedHttpClient(user_agent="short")


def test_429_with_retry_after_and_5xx_retry() -> None:
    calls = 0
    sleeps: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        assert "RocketTest/1.0" in request.headers["User-Agent"]
        if calls == 1:
            return httpx.Response(429, headers={"Retry-After": "3"})
        if calls == 2:
            return httpx.Response(503, text="Service Unavailable")
        return httpx.Response(200, json={"ok": True})

    with RateLimitedHttpClient(
        user_agent="RocketTest/1.0 (mailto:test@example.com)",
        max_retries=3,
        min_interval_seconds=0.0,
        backoff_base_seconds=0.1,
        transport=httpx.MockTransport(handler),
        sleep_fn=sleeps.append,
    ) as client:
        data = client.get_json("https://example.org/sparql")

    assert data == {"ok": True}
    assert calls == 3
    assert sleeps[0] == 3.0
    assert sleeps[1] >= 0.1


def test_network_timeout_retries_then_raises() -> None:
    sleeps: list[float] = []

    def handler(_: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out")

    with RateLimitedHttpClient(
        user_agent="RocketTest/1.0 (mailto:test@example.com)",
        max_retries=2,
        min_interval_seconds=0.0,
        backoff_base_seconds=0.05,
        transport=httpx.MockTransport(handler),
        sleep_fn=sleeps.append,
    ) as client, pytest.raises(HttpClientError, match="failed after 3 attempts"):
        client.get_json("https://example.org/sparql")

    assert len(sleeps) == 2


def test_malformed_json_raises_http_client_error() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"not-json{{{")

    with RateLimitedHttpClient(
        user_agent="RocketTest/1.0 (mailto:test@example.com)",
        max_retries=0,
        min_interval_seconds=0.0,
        transport=httpx.MockTransport(handler),
    ) as client, pytest.raises(HttpClientError, match="Malformed JSON"):
        client.get_json("https://example.org/sparql")


def test_rate_limit_enforces_minimum_interval() -> None:
    now = 100.0
    sleeps: list[float] = []

    def clock() -> float:
        return now

    def sleep(seconds: float) -> None:
        nonlocal now
        sleeps.append(seconds)
        now += seconds

    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"ok": True})

    with RateLimitedHttpClient(
        user_agent="RocketTest/1.0 (mailto:test@example.com)",
        min_interval_seconds=1.5,
        transport=httpx.MockTransport(handler),
        sleep_fn=sleep,
        clock_fn=clock,
    ) as client:
        client.get_json("https://example.org/1")
        now += 0.5
        client.get_json("https://example.org/2")

    assert sleeps == [pytest.approx(1.0)]
