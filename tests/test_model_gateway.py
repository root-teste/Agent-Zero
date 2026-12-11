"""Gateway do modelo local: só texto, chave própria, limites e nada de detalhe interno."""
import json
import threading

import pytest
from fastapi.testclient import TestClient

from core import model_gateway
from core.model_gateway import GatewayConfig, build_app

KEY = "chave-sintetica-do-gateway"
AUTH = {"Authorization": "Bearer " + KEY}


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("MODEL_GATEWAY_KEY", KEY)
    monkeypatch.setenv("OLLAMA_MODEL", "local-9b")
    monkeypatch.setenv("OLLAMA_LAB_MODEL", "lab-9b")
    monkeypatch.setenv("MODEL_GATEWAY_MODELS", "local-9b,lab-9b")
    monkeypatch.setenv("MODEL_GATEWAY_MAX_TOKENS", "512")
    monkeypatch.setenv("MODEL_GATEWAY_RPM", "100")
    monkeypatch.setenv("MODEL_GATEWAY_QUEUE_WAIT", "1")
    monkeypatch.setattr(model_gateway, "_audit", lambda *a, **k: None)


def _ok(content="olá"):
    return 200, {"model": "local-9b", "message": {"role": "assistant", "content": content},
                 "done": True, "done_reason": "stop", "prompt_eval_count": 3, "eval_count": 2}


def _client(transport):
    calls = []

    def post(url, payload):
        calls.append((url, payload))
        return transport(url, payload)

    return TestClient(build_app(GatewayConfig(), post=post)), calls


def _body(**extra):
    return {"model": "local-9b", "messages": [{"role": "user", "content": "oi"}], **extra}


def test_requires_own_key(env):
    client, calls = _client(lambda u, p: _ok())
    assert client.post("/v1/chat/completions", json=_body()).status_code == 401
    assert client.post("/v1/chat/completions", json=_body(), headers={"Authorization": "Bearer errada"}).status_code == 401
    assert client.get("/v1/models").status_code == 401
    assert calls == []


def test_no_key_configured_refuses_everyone(env, monkeypatch):
    monkeypatch.setenv("MODEL_GATEWAY_KEY", "")
    client, _ = _client(lambda u, p: _ok())
    assert client.post("/v1/chat/completions", json=_body(), headers={"Authorization": "Bearer "}).status_code == 401


def test_lab_model_never_listed_or_served(env):
    client, calls = _client(lambda u, p: _ok())
    models = client.get("/v1/models", headers=AUTH).json()["data"]
    assert [m["id"] for m in models] == ["local-9b"]
    assert client.post("/v1/chat/completions", json=_body(model="lab-9b"), headers=AUTH).status_code == 404
    assert calls == []


def test_forwards_text_only_and_clamps_tokens(env):
    client, calls = _client(lambda u, p: _ok("resposta"))
    r = client.post("/v1/chat/completions", json=_body(max_tokens=99999, temperature=0.2, user="x"), headers=AUTH)
    assert r.status_code == 200
    data = r.json()
    assert data["choices"][0]["message"] == {"role": "assistant", "content": "resposta"}
    assert data["usage"] == {"prompt_tokens": 3, "completion_tokens": 2, "total_tokens": 5}
    url, payload = calls[0]
    assert url.endswith("/api/chat")
    assert payload["stream"] is False and payload["think"] is False
    assert payload["options"]["num_predict"] == 512 and payload["options"]["temperature"] == 0.2
    assert set(payload) == {"model", "messages", "stream", "think", "options"}


@pytest.mark.parametrize("extra", [
    {"tools": [{"type": "function", "function": {"name": "x"}}]},
    {"functions": [{"name": "x"}]},
    {"tool_choice": "auto"},
])
def test_rejects_tools(env, extra):
    client, calls = _client(lambda u, p: _ok())
    assert client.post("/v1/chat/completions", json=_body(**extra), headers=AUTH).status_code == 400
    assert calls == []


def test_rejects_tool_role_stream_and_big_body(env, monkeypatch):
    client, calls = _client(lambda u, p: _ok())
    bad = {"model": "local-9b", "messages": [{"role": "tool", "content": "x"}]}
    assert client.post("/v1/chat/completions", json=bad, headers=AUTH).status_code == 400
    assert client.post("/v1/chat/completions", json=_body(stream=True), headers=AUTH).status_code == 400
    monkeypatch.setenv("MODEL_GATEWAY_MAX_BODY", "50")
    small, _ = _client(lambda u, p: _ok())
    assert small.post("/v1/chat/completions", json=_body(), headers=AUTH).status_code == 413
    assert calls == []


def test_upstream_tool_calls_and_errors_hide_details(env):
    tool = lambda u, p: (200, {"message": {"role": "assistant", "content": "", "tool_calls": [{"id": "1"}]}})
    client, _ = _client(tool)
    r = client.post("/v1/chat/completions", json=_body(), headers=AUTH)
    assert r.status_code == 502

    def boom(u, p):
        raise ConnectionError("http://127.0.0.1:11434 recusou SEGREDO-INTERNO")

    client, _ = _client(boom)
    r = client.post("/v1/chat/completions", json=_body(), headers=AUTH)
    assert r.status_code == 502 and "SEGREDO" not in r.text and "11434" not in r.text


def test_rate_limit(env, monkeypatch):
    monkeypatch.setenv("MODEL_GATEWAY_RPM", "2")
    client, _ = _client(lambda u, p: _ok())
    codes = [client.post("/v1/chat/completions", json=_body(), headers=AUTH).status_code for _ in range(3)]
    assert codes == [200, 200, 429]


def test_one_generation_at_a_time(env):
    release = threading.Event()
    started = threading.Event()

    def slow(u, p):
        started.set()
        release.wait(5)
        return _ok()

    client, _ = _client(slow)
    first = {}
    t = threading.Thread(target=lambda: first.setdefault("r", client.post("/v1/chat/completions", json=_body(), headers=AUTH)))
    t.start()
    assert started.wait(5)
    second = client.post("/v1/chat/completions", json=_body(), headers=AUTH)
    release.set()
    t.join(5)
    assert second.status_code == 503
    assert first["r"].status_code == 200


def test_main_refuses_without_key(env, monkeypatch):
    monkeypatch.setenv("MODEL_GATEWAY_KEY", "")
    with pytest.raises(SystemExit):
        model_gateway.main()
