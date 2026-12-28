"""Testes para rate limiting."""
import pytest
from core.guard.rate_limiter import RateLimiter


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


def test_client_key_ignores_forwarded_for_from_untrusted_peer(monkeypatch):
    from starlette.requests import Request
    from core.guard import rate_limiter
    monkeypatch.setattr(rate_limiter, "TRUSTED_PROXIES", set())

    def request(peer, forwarded):
        return Request({
            "type": "http", "method": "GET", "path": "/", "query_string": b"",
            "headers": [(b"x-forwarded-for", forwarded.encode())] if forwarded else [],
            "client": (peer, 1234), "server": ("127.0.0.1", 8000), "scheme": "http",
        })

    attacker = request("203.0.113.9", "1.2.3.4")
    assert rate_limiter.client_key(attacker) == "203.0.113.9"

    monkeypatch.setattr(rate_limiter, "TRUSTED_PROXIES", {"127.0.0.1"})
    through_proxy = request("127.0.0.1", "198.51.100.7, 10.0.0.2")
    assert rate_limiter.client_key(through_proxy) == "198.51.100.7"


def test_rate_limiter_bounds_bucket_memory():
    limiter = RateLimiter(max_requests=5, window_seconds=60, max_buckets=50)
    for index in range(500):
        allowed, _ = limiter.check(f"client-{index}")
        assert allowed
    assert len(limiter._buckets) <= 50
    # O expurgo de chaves antigas não bloqueia clientes dentro da janela.
    limiter2 = RateLimiter(max_requests=1, window_seconds=0.01)
    limiter2.check("old")
    import time
    time.sleep(0.02)
    limiter2._checks = 255
    limiter2.check("new")
    assert "old" not in limiter2._buckets
