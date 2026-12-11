"""Rate limiting simples por origem para proteger a API local."""
import time
from collections import defaultdict
from threading import Lock
from fastapi import Request, HTTPException
from .config import settings


class RateLimiter:
    """Token bucket por chave (IP ou identidade), sem dependências externas."""

    def __init__(self, max_requests=60, window_seconds=60):
        self._buckets = defaultdict(list)
        self._lock = Lock()
        self._max_requests = max_requests
        self._window = window_seconds

    def _prune(self, key, now):
        self._buckets[key] = [t for t in self._buckets[key] if now - t < self._window]

    def check(self, key):
        """Devolve (permitido, segundos até próximo pedido)."""
        now = time.monotonic()
        with self._lock:
            self._prune(key, now)
            if len(self._buckets[key]) >= self._max_requests:
                oldest = self._buckets[key][0]
                return False, int(self._window - (now - oldest)) + 1
            self._buckets[key].append(now)
            return True, 0

    def status(self, key):
        """Devolve o estado atual para uma chave (sem consumir pedido)."""
        now = time.monotonic()
        with self._lock:
            self._prune(key, now)
            return {
                "remaining": max(0, self._max_requests - len(self._buckets[key])),
                "limit": self._max_requests,
                "window_seconds": self._window,
            }


# Limites por endpoint; mais restritivos para geração e escrita.
CHAT_LIMIT = getattr(settings, "RATE_LIMIT_CHAT", 10)
CHAT_WINDOW = getattr(settings, "RATE_LIMIT_CHAT_WINDOW", 60)
GENERAL_LIMIT = getattr(settings, "RATE_LIMIT_GENERAL", 120)
GENERAL_WINDOW = getattr(settings, "RATE_LIMIT_GENERAL_WINDOW", 60)

chat_limiter = RateLimiter(max_requests=CHAT_LIMIT, window_seconds=CHAT_WINDOW)
general_limiter = RateLimiter(max_requests=GENERAL_LIMIT, window_seconds=GENERAL_WINDOW)


def client_key(request: Request) -> str:
    """Chave de rate limit por origem; sem guardar dados do cliente."""
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    if request.client:
        return request.client.host
    return "unknown"


def require_chat_rate(request: Request):
    key = client_key(request)
    allowed, retry_after = chat_limiter.check(key)
    if not allowed:
        raise HTTPException(429, detail={
            "error": "Limite de mensagens excedido",
            "retry_after_seconds": retry_after,
        })


def require_general_rate(request: Request):
    key = client_key(request)
    allowed, retry_after = general_limiter.check(key)
    if not allowed:
        raise HTTPException(429, detail={
            "error": "Muitos pedidos",
            "retry_after_seconds": retry_after,
        })
