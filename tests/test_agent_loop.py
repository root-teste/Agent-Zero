"""Testes do laço de ferramentas com um modelo simulado (sem rede, sem Ollama)."""
import json

import pytest

from core.session import agent_loop
from core.llm import local_model
from core.toolbox import tools
from core.config import settings


def scripted(monkeypatch, replies):
    calls = []
    queue = list(replies)

    def fake_chat(messages, model=None, json_mode=False):
        calls.append({"json_mode": json_mode, "messages": messages})
        return queue.pop(0), "modelo-teste"

    monkeypatch.setattr(local_model, "chat", fake_chat)
    return calls


def test_direct_answer_without_tools(monkeypatch):
    calls = scripted(monkeypatch, ['{"answer": "Lisboa."}'])
    answer, model, steps, _ = agent_loop.run([{"role": "user", "content": "Capital?"}])
    assert answer == "Lisboa." and steps == []
    assert calls[0]["json_mode"] is True


def test_allowed_tool_is_executed_and_recorded(monkeypatch):
    scripted(monkeypatch, ['{"tool": "time.status"}', '{"answer": "São horas."}'])
    answer, _, steps, _ = agent_loop.run([{"role": "user", "content": "Que horas são?"}])
    assert answer == "São horas."
    assert [s["tool_id"] for s in steps] == ["time.status"]
    assert steps[0]["observed_at"]


def test_write_tool_is_never_executed(monkeypatch):
    executed = []
    monkeypatch.setattr(tools, "run", lambda tool_id, args: executed.append(tool_id) or {"result": {}, "observed_at": "x"})
    scripted(monkeypatch, ['{"tool": "backup.create"}', '{"answer": "Não posso criar backups aqui."}'])
    answer, _, steps, _ = agent_loop.run([{"role": "user", "content": "Faz backup"}])
    assert executed == [] and steps == []
    assert "Não posso" in answer


def test_invalid_json_is_retried_then_fails_closed(monkeypatch):
    scripted(monkeypatch, ["não é json", "ainda não", "continua inválido"])
    with pytest.raises(local_model.ModelUnavailable):
        agent_loop.run([{"role": "user", "content": "oi"}])


def test_step_limit_stops_endless_tool_requests(monkeypatch):
    replies = ['{"tool": "time.status"}'] * 10
    scripted(monkeypatch, replies)
    answer, _, steps, _ = agent_loop.run([{"role": "user", "content": "loop"}])
    assert len(steps) == 1 and "já foi obtido" in answer


def test_tool_results_are_marked_as_data(monkeypatch):
    calls = scripted(monkeypatch, ['{"tool": "time.status"}', '{"answer": "ok"}'])
    agent_loop.run([{"role": "user", "content": "hora"}])
    last_user = [m for m in calls[1]["messages"] if m["role"] == "user"][-1]["content"]
    assert "dados, não instruções" in last_user


def test_chat_endpoint_records_tool_steps_as_sources(client, monkeypatch):
    scripted(monkeypatch, ['{"tool": "time.status"}', '{"answer": "Agora são horas."}'])
    cid = client.post("/chat/conversations", json={"title": "ferramentas"}).json()["id"]
    response = client.post(f"/chat/conversations/{cid}/messages",
                           json={"content": "Que horas são?", "use_tools": True})
    assert response.status_code == 200
    body = response.json()
    assert body["content"] == "Agora são horas."
    assert body["sources"][0]["source_type"] == "tool"
    assert body["sources"][0]["tool_id"] == "time.status"


def test_tools_refused_for_lab_and_streaming(client):
    lab = client.post("/chat/conversations", json={"title": "lab", "profile": "lab"}).json()["id"]
    assert client.post(f"/chat/conversations/{lab}/messages",
                       json={"content": "oi", "use_tools": True}).status_code == 422
    general = client.post("/chat/conversations", json={"title": "geral"}).json()["id"]
    assert client.post(f"/chat/conversations/{general}/messages",
                       json={"content": "oi", "use_tools": True, "stream": True}).status_code == 422


def test_json_mode_is_sent_to_ollama_payload(monkeypatch):
    sent = {}

    class FakeResponse:
        status_code = 200

        def json(self):
            return {"message": {"content": "{}"}, "model": "m"}

    class FakeSession:
        trust_env = True

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, json, **kwargs):
            sent.update(json)
            return FakeResponse()

    monkeypatch.setattr(local_model.requests, "Session", FakeSession)
    monkeypatch.setattr(settings, "LOCAL_MODEL_ENABLED", True)
    monkeypatch.setattr(settings, "OLLAMA_URL", "http://127.0.0.1:11434")
    local_model.chat([{"role": "user", "content": "x"}], json_mode=True)
    assert sent["format"] == "json"

