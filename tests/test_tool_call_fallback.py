import json

from core.llm import local_model
from core.session import session_agent


def _session(events):
    s = session_agent.Session(confirm=lambda *a, **k: False, on_event=lambda kind, data: events.append(kind))
    s.mode = "local"
    s.tool_mode = "native"
    return s


def test_parser_do_ollama_falha_e_a_etapa_refaz_em_json(monkeypatch):
    events = []
    s = _session(events)

    def broken(*a, **k):
        raise local_model.ToolCallUnparsed("500")

    seen = {}

    def json_model(messages):
        seen["system"] = messages[0]["content"]
        seen["roles"] = [m["role"] for m in messages]
        return json.dumps({"tool": "brain.search", "args": {"query": "tarefas"}}), "qwen3.5:9b"

    monkeypatch.setattr(local_model, "chat_tools", broken)
    monkeypatch.setattr(s, "_model", json_model)
    working = [{"role": "system", "content": "x"},
               {"role": "user", "content": "liste as tarefas"},
               {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "files.list", "arguments": {"path": "/"}}}]},
               {"role": "user", "content": "resultado"}]
    decision, model, keep = s._decide(working)
    assert decision == {"tool": "brain.search", "args": {"query": "tarefas"}}
    assert keep["tool_calls"][0]["function"]["name"] == "brain.search"
    assert "Responda SEMPRE com UM objeto JSON" in seen["system"]
    assert "tool" not in seen["roles"]
    assert s.tool_mode == "native"
    assert "progress" in events


def test_resposta_final_no_modo_json(monkeypatch):
    s = _session([])
    monkeypatch.setattr(local_model, "chat_tools", lambda *a, **k: (_ for _ in ()).throw(local_model.ToolCallUnparsed("500")))
    monkeypatch.setattr(s, "_model", lambda messages: (json.dumps({"answer": "pronto"}), "m"))
    decision, _, keep = s._decide([{"role": "system", "content": "x"}, {"role": "user", "content": "oi"}])
    assert decision == {"answer": "pronto"} and keep == {"role": "assistant", "content": "pronto"}
