"""Registo de capacidades: destinos locais, escrita sempre por aprovação, sem vazamento e fallback limitado."""
import pytest

from core.toolbox import capabilities
from core.llm import local_model
from core.config import settings


def test_every_destination_is_local_and_no_capability_writes_directly():
    for item in capabilities.REGISTRY:
        assert not (item.can_read and item.can_write and item.id.startswith("model")), item.id
    write_capable = [item.id for item in capabilities.REGISTRY if item.can_write]
    assert write_capable == ["actions.write"]
    assert capabilities._loopback_endpoint() in (None, settings.OLLAMA_URL.rstrip("/"))


@pytest.fixture
def unavailable_transport(monkeypatch):
    def unavailable(*args, **kwargs):
        raise capabilities.requests.ConnectionError("synthetic unavailable service")
    monkeypatch.setattr(capabilities.requests.Session, "get", unavailable)


def test_model_unreachable_is_reported_without_raising(monkeypatch, unavailable_transport):
    monkeypatch.setattr(settings, "LOCAL_MODEL_ENABLED", True)
    monkeypatch.setattr(settings, "OLLAMA_URL", "http://127.0.0.1:1")
    state = capabilities._ollama_status()
    assert state == {"status": "indisponivel"}


def test_status_has_no_addresses_or_internal_errors(client, monkeypatch, unavailable_transport):
    monkeypatch.setattr(settings, "OLLAMA_URL", "http://127.0.0.1:1")
    body = client.get("/capabilities").json()
    text = str(body)
    assert "127.0.0.1" not in text and "http" not in text
    ids = {item["id"]: item for item in body["capabilities"]}
    assert ids["worker.wsl"]["status"] == "nao_ativado"
    assert body["external_delegation"] is False


def test_chat_retries_once_only_on_connect_timeout(monkeypatch):
    attempts = []

    class FakeResponse:
        status_code = 200

        def json(self):
            return {"message": {"content": "ok"}, "model": "m"}

    class FakeSession:
        trust_env = True

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, json, **kwargs):
            attempts.append(1)
            if len(attempts) == 1:
                raise local_model.requests.ConnectTimeout("primeira tentativa falha")
            return FakeResponse()

    monkeypatch.setattr(local_model.requests, "Session", FakeSession)
    monkeypatch.setattr(settings, "LOCAL_MODEL_ENABLED", True)
    monkeypatch.setattr(settings, "OLLAMA_URL", "http://127.0.0.1:11434")
    content, model = local_model.chat([{"role": "user", "content": "x"}])
    assert content == "ok" and len(attempts) == 2


def test_chat_gives_up_after_two_failures_without_leaking(monkeypatch):
    class FakeSession:
        trust_env = True

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, json, **kwargs):
            raise local_model.requests.ConnectionError("C:\\interno\\detalhe")

    monkeypatch.setattr(local_model.requests, "Session", FakeSession)
    monkeypatch.setattr(settings, "LOCAL_MODEL_ENABLED", True)
    monkeypatch.setattr(settings, "OLLAMA_URL", "http://127.0.0.1:11434")
    with pytest.raises(local_model.ModelUnavailable) as info:
        local_model.chat([{"role": "user", "content": "x"}])
    assert "interno" not in str(info.value)
