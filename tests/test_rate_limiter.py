"""Testes para rate limiting."""
import pytest
from core.rate_limiter import RateLimiter


def test_rate_limiter_allows_within_limit():
    limiter = RateLimiter(max_requests=3, window_seconds=60)
    allowed, _ = limiter.check("client-a")
    assert allowed
    allowed, _ = limiter.check("client-a")
    assert allowed
    allowed, _ = limiter.check("client-a")
    assert allowed


def test_rate_limiter_blocks_after_limit():
    limiter = RateLimiter(max_requests=2, window_seconds=60)
    allowed, _ = limiter.check("client-b")
    assert allowed
    allowed, _ = limiter.check("client-b")
    assert allowed
    allowed, retry_after = limiter.check("client-b")
    assert not allowed
    assert retry_after > 0


def test_rate_limiter_isolates_clients():
    limiter = RateLimiter(max_requests=1, window_seconds=60)
    allowed, _ = limiter.check("client-c")
    assert allowed
    allowed, _ = limiter.check("client-d")
    assert allowed  # Cliente diferente não é bloqueado


def test_rate_limiter_status():
    limiter = RateLimiter(max_requests=5, window_seconds=60)
    status = limiter.status("client-e")
    assert status["remaining"] == 5
    assert status["limit"] == 5
    limiter.check("client-e")
    status = limiter.status("client-e")
    assert status["remaining"] == 4
