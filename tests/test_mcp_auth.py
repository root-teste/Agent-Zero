"""Autenticação do MCP: só loopback sem chave; LAN só com bearer ou IP liberado no .env."""
import asyncio

import pytest

from core.mcp_server import _BearerAuthMiddleware


async def _inner(scope, receive, send):
    await send({"type": "http.response.start", "status": 200, "headers": []})
    await send({"type": "http.response.body", "body": b"ok"})


def _call(mw, ip, headers=()):
    sent = []

    async def send(message):
        sent.append(message)

    async def receive():
        return {"type": "http.request", "body": b""}

    scope = {"type": "http", "method": "POST", "path": "/messages", "client": (ip, 5555),
             "headers": [(k.encode(), v.encode()) for k, v in headers]}
    asyncio.run(mw(scope, receive, send))
    return sent[0]["status"]


@pytest.fixture(autouse=True)
def no_extra_ips(monkeypatch):
    monkeypatch.delenv("MCP_ALLOWED_IPS", raising=False)


def test_loopback_passes_lan_needs_key():
    mw = _BearerAuthMiddleware(_inner, "k-sintetica")
    assert _call(mw, "127.0.0.1") == 200
    assert _call(mw, "10.20.0.109") == 401
    assert _call(mw, "10.20.0.109", [("authorization", "Bearer errada")]) == 401
    assert _call(mw, "10.20.0.109", [("authorization", "Bearer k-sintetica")]) == 200
    assert _call(mw, "10.20.0.109", [("x-api-key", "k-sintetica")]) == 200


def test_empty_key_never_matches():
    mw = _BearerAuthMiddleware(_inner, "")
    assert _call(mw, "10.20.0.50") == 401
    assert _call(mw, "10.20.0.50", [("authorization", "Bearer ")]) == 401


def test_allowed_ips_come_from_env(monkeypatch):
    monkeypatch.setenv("MCP_ALLOWED_IPS", "10.20.0.109")
    mw = _BearerAuthMiddleware(_inner, "k-sintetica")
    assert _call(mw, "10.20.0.109") == 200
    assert _call(mw, "10.20.0.90") == 401
