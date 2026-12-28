"""Regressões de retrabalho: nenhum modelo real, GPU ou rede é usado."""
import json
from threading import Event
import pytest
from core.session import agent_loop
from core.llm import local_model
from core.toolbox import tools
from core.config import settings
from core.routers import chat
from tests.test_agent_loop import scripted


def test_duplicate_read_stops_before_second_execution_and_third_inference(monkeypatch):
    executed = []
    monkeypatch.setattr(tools, "run", lambda tool, args: executed.append(tool) or {"result": {"value": 1}, "observed_at": "now"})
    calls = scripted(monkeypatch, ['{"tool":"time.status"}', '{"tool":"time.status"}'])
    answer, _, steps, _ = agent_loop.run([{"role":"user", "content":"synthetic"}])
    assert len(calls) == 2 and executed == ["time.status"] and len(steps) == 1
    assert "já foi obtido" in answer


def test_duplicate_proposal_with_changed_reason_is_still_single_proposal(monkeypatch):
    scripted(monkeypatch, ['{"propose":{"tool":"backup.create","reason":"first"}}', '{"propose":{"tool":"backup.create","reason":"different wording"}}'])
    answer, _, steps, proposals = agent_loop.run([{"role":"user", "content":"synthetic"}])
    assert steps == [] and len(proposals) == 1 and "repetiu uma proposta" in answer


@pytest.mark.parametrize("payload", [
    {"tool":"time.status", "answer":"done"},
    {"propose":{"tool":"backup.create", "every_minutes":"60"}},
    {"propose":{"tool":"backup.create", "every_minutes":True}},
    {"propose":{"tool":"backup.create", "every_minutes":None}},
    {"propose":{"tool":"backup.create", "command":"anything"}},
    {"propose":{"tool":"backup.create", "reason":42}},
])
def test_ambiguous_decisions_are_not_silently_reinterpreted(payload):
    assert agent_loop._parse(json.dumps(payload)) is None


def test_stream_request_appears_once_in_model_context(client, monkeypatch):
    captured = []
    def generate(messages, **kwargs):
        captured.extend(messages)
        yield "chunk", "ok"
        yield "done", "synthetic"
    monkeypatch.setattr(local_model, "iter_chat", generate)
    cid = client.post("/chat/conversations", json={"title":"test"}).json()["id"]
    r = client.post(f"/chat/conversations/{cid}/messages", json={"content":"UNIQUE_REQUEST_MARKER", "stream":True})
    assert r.status_code == 200
    assert sum(m["content"] == "UNIQUE_REQUEST_MARKER" for m in captured) == 1
    assert len(client.get(f"/chat/conversations/{cid}").json()["messages"]) == 2


@pytest.fixture
def fake_transport(monkeypatch):
    monkeypatch.setattr(settings, "LOCAL_MODEL_ENABLED", True)
    monkeypatch.setattr(settings, "OLLAMA_URL", "http://127.0.0.1:11434")
    class Response:
        status_code = 200
        closed = False
        packets = []
        def iter_lines(self):
            for packet in self.packets:
                yield packet if isinstance(packet, bytes) else json.dumps(packet).encode()
        def close(self):
            self.closed = True
    response = Response()
    class Session:
        calls = 0
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def post(self, *args, **kwargs):
            Session.calls += 1
            return response
    monkeypatch.setattr(local_model.requests, "Session", Session)
    return response, Session


def test_stream_eof_without_done_is_failure_not_success(fake_transport):
    response, session = fake_transport
    response.packets = [{"message":{"content":"partial"}}]
    generator = local_model.iter_chat([{"role":"user", "content":"test"}])
    assert next(generator) == ("chunk", "partial")
    with pytest.raises(local_model.ModelUnavailable): next(generator)
    assert response.closed and session.calls == 1


@pytest.mark.parametrize("packet", [b"not JSON", {"error":"private internal error"}, [], {"message": [1]}, {"message":{"content":42}}])
def test_invalid_stream_fails_without_retry_or_error_disclosure(fake_transport, packet):
    response, session = fake_transport
    response.packets = [packet]
    with pytest.raises(local_model.ModelUnavailable) as error:
        list(local_model.iter_chat([{"role":"user", "content":"test"}]))
    assert "private" not in str(error.value) and response.closed and session.calls == 1


def test_stream_output_limit_closes_connection(fake_transport, monkeypatch):
    response, _ = fake_transport
    monkeypatch.setattr(local_model, "MAX_OUTPUT_CHARS", 3)
    response.packets = [{"message":{"content":"too long"}}, {"done":True}]
    with pytest.raises(local_model.ModelUnavailable, match="limite"):
        list(local_model.iter_chat([{"role":"user", "content":"test"}]))
    assert response.closed


def test_hidden_thinking_also_counts_towards_stream_output_limit(fake_transport, monkeypatch):
    response, _ = fake_transport
    monkeypatch.setattr(local_model, "MAX_OUTPUT_CHARS", 3)
    response.packets = [{"message":{"thinking":"too long"}}]
    with pytest.raises(local_model.ModelUnavailable, match="limite"):
        list(local_model.iter_chat([{"role":"user", "content":"test"}]))
    assert response.closed


def test_stream_elapsed_limit_is_not_only_idle_timeout(fake_transport, monkeypatch):
    response, _ = fake_transport
    response.packets = [{"message":{"content":"x"}}]
    ticks = iter([0, local_model.MAX_STREAM_SECONDS + 1])
    monkeypatch.setattr(local_model, "monotonic", lambda: next(ticks))
    with pytest.raises(local_model.GenerationBudgetExceeded):
        list(local_model.iter_chat([{"role":"user", "content":"test"}]))
    assert response.closed


def test_cancel_before_start_does_not_send_inference(fake_transport):
    _, session = fake_transport
    cancel = Event()
    cancel.set()
    with pytest.raises(local_model.GenerationCancelled):
        list(local_model.iter_chat([{"role":"user", "content":"test"}], cancel_event=cancel))
    assert session.calls == 0


def test_ambiguous_connection_failure_is_not_automatically_retried(fake_transport):
    _, session = fake_transport
    attempts = []
    def broken(*args, **kwargs):
        attempts.append(1)
        raise local_model.requests.ConnectionError("connection may already have reached inference")
    session.post = broken
    with pytest.raises(local_model.ModelUnavailable):
        local_model.chat([{"role":"user", "content":"test"}])
    assert len(attempts) == 1


def test_universal_prompt_limit_rejects_before_transport(fake_transport):
    _, session = fake_transport
    with pytest.raises(local_model.ModelUnavailable, match="contexto"):
        local_model.chat([{"role":"user", "content":"x" * (local_model.MAX_PROMPT_CHARS + 1)}])
    assert session.calls == 0


def test_fast_tool_decisions_have_explicit_temperature():
    with local_model.reasoning_mode(False):
        body = local_model._payload([], settings.OLLAMA_MODEL, False, True)
    assert body["options"]["temperature"] == 0.2 and body["think"] is False
