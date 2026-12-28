from core.llm import local_model
from core.config import settings


def test_conversation_persists_and_failure_does_not_add_turn(client, monkeypatch):
    cid = client.post("/chat/conversations", json={"title": "Teste"}).json()["id"]
    monkeypatch.setattr(local_model, "chat", lambda messages: ("Resposta de teste", "modelo-teste"))
    response = client.post(f"/chat/conversations/{cid}/messages", json={"content": "Olá"})
    assert response.status_code == 200
    assert response.json()["model"] == "modelo-teste"
    def fail(messages):
        raise local_model.ModelUnavailable("Indisponível")
    monkeypatch.setattr(local_model, "chat", fail)
    assert client.post(f"/chat/conversations/{cid}/messages", json={"content": "Repetir"}).status_code == 503
    history = client.get(f"/chat/conversations/{cid}").json()
    messages = history["messages"]
    assert [m["role"] for m in messages] == ["user", "assistant"]
    assert messages[0]["content"] == "Olá"


def test_private_model_rejects_remote_before_network(monkeypatch):
    monkeypatch.setattr(settings, "LOCAL_MODEL_ENABLED", True)
    monkeypatch.setattr(settings, "OLLAMA_URL", "https://example.com")
    import pytest
    with pytest.raises(local_model.ModelUnavailable, match="loopback"):
        local_model.chat([])


def test_missing_conversation_and_auth(client):
    assert client.get("/chat/conversations/999").status_code == 404
    client.headers.clear()
    assert client.get("/chat/conversations").status_code in (401, 403, 422)


def test_lab_has_separate_history_and_cannot_read_memory(client, monkeypatch):
    general = client.post("/chat/conversations", json={"title": "Privada"}).json()["id"]
    lab = client.post("/chat/conversations", json={"title": "Lab", "profile": "lab"}).json()["id"]
    seen = []
    def respond(messages, model=None):
        seen.append((messages, model))
        return "Teste", model or settings.OLLAMA_MODEL
    monkeypatch.setattr(local_model, "chat", respond)
    client.post(f"/chat/conversations/{general}/messages", json={"content": "marcador-privado"})
    assert client.post(f"/chat/conversations/{lab}/messages", json={"content": "Teste", "use_memory": True}).status_code == 422
    assert client.post(f"/chat/conversations/{lab}/messages", json={"content": "Teste"}).status_code == 200
    assert seen[-1][1] == settings.OLLAMA_LAB_MODEL
    assert "marcador-privado" not in str(seen[-1][0])
    assert client.post("/chat/conversations", json={"profile": "unknown"}).status_code == 422
