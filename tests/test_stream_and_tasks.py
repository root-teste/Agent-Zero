"""Streaming real, cancelamento, e tarefas com aprovação (modelo e ferramentas simulados)."""
import json

import pytest

from core.session import agent_tasks
from core.llm import local_model
from core import models
from core.toolbox import tools
from core.database import SessionLocal
from core.routers import chat


def events_of(generator):
    out = []
    for raw in generator:
        assert raw.startswith("data: ")
        out.append(json.loads(raw[len("data: "):]))
    return out


def test_chunks_are_emitted_while_model_is_still_producing(client, monkeypatch):
    log = []

    def fake_iter(messages, model=None, cancel_event=None):
        for piece in ["Olá", " mundo", "!"]:
            log.append(("produced", piece))
            yield "chunk", piece
        yield "done", "modelo-teste"

    monkeypatch.setattr(local_model, "iter_chat", fake_iter)
    cid = client.post("/chat/conversations", json={"title": "stream"}).json()["id"]
    body = chat.Turn(content="oi", stream=True)
    seen = []
    for event in events_of(chat._stream_events(cid, body, "general")):
        seen.append(event["type"] if event["type"] != "chunk" else "chunk:" + event["content"])
        if event["type"] == "chunk":
            # Quando o cliente recebe este fragmento, o modelo ainda não produziu o seguinte.
            assert ("produced", event["content"]) in log
    assert seen == ["sources", "chunk:Olá", "chunk: mundo", "chunk:!", "done"]
    history = client.get(f"/chat/conversations/{cid}").json()["messages"]
    assert [m["content"] for m in history] == ["oi", "Olá mundo!"]
    assert history[1]["model"] == "modelo-teste"


def test_cancel_mid_stream_saves_no_partial_reply(client, monkeypatch):
    def fake_iter(messages, model=None, cancel_event=None):
        yield "chunk", "parte"
        raise local_model.GenerationCancelled("cancelado")

    monkeypatch.setattr(local_model, "iter_chat", fake_iter)
    cid = client.post("/chat/conversations", json={"title": "cancel"}).json()["id"]
    events = events_of(chat._stream_events(cid, chat.Turn(content="pergunta", stream=True), "general"))
    assert events[-1]["type"] == "cancelled"
    history = client.get(f"/chat/conversations/{cid}").json()["messages"]
    assert [m["role"] for m in history] == ["user"]


def test_stream_refuses_when_another_generation_is_running(client, monkeypatch):
    monkeypatch.setattr(local_model, "iter_chat", lambda *a, **k: iter([("done", "x")]))
    cid = client.post("/chat/conversations", json={"title": "busy"}).json()["id"]
    assert chat.generation_lock.acquire(blocking=False)
    try:
        events = events_of(chat._stream_events(cid, chat.Turn(content="oi", stream=True), "general"))
    finally:
        chat.generation_lock.release()
    assert events == [{"type": "error", "error": "O modelo está ocupado. Aguarde a resposta atual."}]


def test_model_failure_in_stream_is_generic(client, monkeypatch):
    def broken(messages, model=None, cancel_event=None):
        raise local_model.ModelUnavailable("C:\\segredo\\caminho interno")
        yield  # pragma: no cover

    monkeypatch.setattr(local_model, "iter_chat", broken)
    cid = client.post("/chat/conversations", json={"title": "erro"}).json()["id"]
    events = events_of(chat._stream_events(cid, chat.Turn(content="oi", stream=True), "general"))
    assert events[-1] == {"type": "error", "error": "O modelo local está indisponível"}
    assert "segredo" not in json.dumps(events)


@pytest.fixture
def scripted_tasks(monkeypatch):
    executed = []
    monkeypatch.setattr(tools, "run", lambda tool_id, args: executed.append(tool_id) or
                        {"tool_id": tool_id, "result": {"status": "ok", "integrity_verified": True, "size_bytes": 100}, "observed_at": "2026-11-01T00:00:00+00:00"})
    replies = ['{"propose": {"tool": "backup.create", "reason": "guardar uma cópia antes de mudanças"}}',
               '{"answer": "Propus uma cópia; aguarda a sua aprovação."}']

    def fake_chat(messages, model=None, json_mode=False):
        return replies.pop(0), "modelo-teste"

    monkeypatch.setattr(local_model, "chat", fake_chat)
    return executed


def test_proposal_waits_for_approval_then_runs_once(client, scripted_tasks):
    cid = client.post("/chat/conversations", json={"title": "tarefas"}).json()["id"]
    reply = client.post(f"/chat/conversations/{cid}/messages", json={"content": "faz uma cópia", "use_tools": True})
    assert reply.status_code == 200
    body = reply.json()
    assert "aguarda" in body["content"]
    assert scripted_tasks == []
    proposal = next(s for s in body["sources"] if s["source_type"] == "proposal")
    listing = client.get("/agent-tasks", params={"conversation_id": cid, "status": "proposed"}).json()
    assert [t["id"] for t in listing] == [proposal["task_id"]]
    task_id = proposal["task_id"]
    approved = client.post(f"/agent-tasks/{task_id}/approve")
    assert approved.status_code == 200
    assert approved.json()["status"] == "done"
    assert scripted_tasks == ["backup.create"]
    assert client.post(f"/agent-tasks/{task_id}/approve").status_code == 409
    assert client.post(f"/agent-tasks/{task_id}/reject").status_code == 409
    assert scripted_tasks == ["backup.create"]


def test_rejected_task_never_runs(client, scripted_tasks):
    cid = client.post("/chat/conversations", json={"title": "rejeitar"}).json()["id"]
    body = client.post(f"/chat/conversations/{cid}/messages", json={"content": "cópia", "use_tools": True}).json()
    task_id = next(s for s in body["sources"] if s["source_type"] == "proposal")["task_id"]
    assert client.post(f"/agent-tasks/{task_id}/reject").json()["status"] == "rejected"
    assert client.post(f"/agent-tasks/{task_id}/approve").status_code == 409
    assert scripted_tasks == []


def test_deleting_conversation_removes_its_tasks(client):
    cid = client.post("/chat/conversations", json={"title": "apagar"}).json()["id"]
    db = SessionLocal()
    try:
        db.add(models.AgentTask(conversation_id=cid, title="Criar backup manual", tool_id="backup.create",
                                reason="x", status="proposed"))
        db.commit()
    finally:
        db.close()
    assert client.delete(f"/chat/conversations/{cid}").status_code == 200
    db = SessionLocal()
    try:
        assert db.query(models.AgentTask).filter_by(conversation_id=cid).count() == 0
    finally:
        db.close()


def test_only_write_tools_can_be_proposed():
    db = SessionLocal()
    try:
        with pytest.raises(ValueError):
            agent_tasks.propose(db, None, "time.status", "ler a hora")
    finally:
        db.close()


def test_task_running_at_restart_is_marked_uncertain_not_repeated():
    db = SessionLocal()
    try:
        task = models.AgentTask(title="Criar backup", tool_id="backup.create", reason="x", status="running")
        db.add(task)
        db.commit()
        task_id = task.id
        assert agent_tasks.reconcile(db) >= 1
        db.refresh(task)
        assert task.status == "uncertain"
        db.delete(task)
        db.commit()
    finally:
        db.close()
    assert task_id is not None
