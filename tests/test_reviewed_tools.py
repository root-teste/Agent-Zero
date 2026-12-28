import json
from unittest.mock import patch

import pytest

from core.toolbox import reviewed_tools as reviewed, tools
from core.llm import local_model
from core.config import settings


def test_catalog_accounts_for_all_reviewed_and_blocked_tools(client):
    rows = {row["id"]: row for row in client.get("/tools").json()}
    assert len(reviewed.ADAPTERS) == 21
    assert all(rows[key]["available"] for key in reviewed.ADAPTERS)
    assert not rows["comm.messages"]["available"]
    assert "pessoal" in rows["comm.messages"]["unavailable_reason"]
    assert "learn.flashcards" not in tools.AGENT_READ_TOOLS
    assert "pentest.report" not in tools.AGENT_READ_TOOLS


@pytest.mark.parametrize("key", ["infra.containers", "infra.services", "logs.errors", "logs.recent", "network.hosts"])
def test_failed_command_never_becomes_empty_success(client, monkeypatch, key):
    monkeypatch.setattr(reviewed, "command", lambda *a: (_ for _ in ()).throw(OSError("PRIVATE_PATH_MARKER")))
    response = client.post(f"/tools/{key}/run", json={})
    assert response.status_code == 200 and response.json()["result"]["available"] is False
    assert "PRIVATE_PATH_MARKER" not in response.text


def test_local_docker_counts_include_first_row_and_no_private_names(monkeypatch):
    monkeypatch.setattr(reviewed, "command", lambda *a: "running\nexited\nrunning\n")
    result = reviewed.containers()
    assert result["total"] == 3 and result["states"] == {"running": 2, "exited": 1}
    monkeypatch.setattr(reviewed, "command", lambda *a: "PRIVATE_MARKER")
    assert reviewed.containers()["available"] is False


def test_logs_return_counts_without_private_message_content(monkeypatch):
    monkeypatch.setattr(reviewed.platform, "system", lambda: "Windows")
    monkeypatch.setattr(reviewed, "command", lambda *a: '<Events><Event xmlns="http://schemas.microsoft.com/win/2004/08/events/event"><System><Level>2</Level></System><EventData>PRIVATE_SECRET_MARKER</EventData></Event></Events>')
    result = reviewed.logs(True)
    assert result["sampled_events"] == 1 and result["levels"] == {"2": 1}
    assert "PRIVATE_SECRET_MARKER" not in json.dumps(result)


def test_docker_cannot_use_remote_environment_or_shell(monkeypatch):
    from pathlib import Path
    from types import SimpleNamespace
    monkeypatch.setattr(reviewed.platform, "system", lambda: "Windows")
    monkeypatch.setattr(Path, "is_file", lambda *a: True)
    monkeypatch.setenv("DOCKER_HOST", "tcp://untrusted.invalid:2375")
    monkeypatch.setenv("DOCKER_CONTEXT", "remote")
    calls = []
    def fake(args, **kw):
        calls.append((args, kw))
        return SimpleNamespace(returncode=0, stdout="running\n")
    monkeypatch.setattr(reviewed.subprocess, "run", fake)
    reviewed.command("docker", [])
    args, kw = calls[0]
    assert args[1:3] == ["--host", "npipe:////./pipe/docker_engine"]
    assert "DOCKER_HOST" not in kw["env"] and "DOCKER_CONTEXT" not in kw["env"]
    assert kw["shell"] is False and kw["timeout"] == 5


def test_memory_tools_reuse_private_canonical_search(client, monkeypatch):
    calls = []
    def search(root, query, limit):
        calls.append((root, query, limit))
        return [{"title": "synthetic", "classification": "private"}]
    monkeypatch.setattr(reviewed.memory, "search", search)
    for key, args in [("learn.notes", {"query": "synthetic"}), ("learn.recommend", {"context": "synthetic"})]:
        result = client.post(f"/tools/{key}/run", json=args)
        assert result.json()["result"]["scope"] == "private_local_memory"
    assert len(calls) == 2
    assert client.post("/tools/learn.notes/run", json={"query": "test", "limit": 1000}).status_code == 422


def test_generation_uses_local_adapter_and_shared_lock(client, monkeypatch):
    calls = []
    def chat(messages, **kw):
        calls.append((messages, kw))
        return '{"summary":"Síntese local"}', "synthetic"
    monkeypatch.setattr(local_model, "chat", chat)
    with patch("core.session.public_agent.send", side_effect=AssertionError("No external provider")):
        result = client.post("/tools/learn.summarize/run", json={"text": "Texto de estudo"}).json()["result"]
    assert result["available"] and result["verified"] is False
    assert calls[0][1]["json_mode"] is True
    from core.routers.chat import generation_lock
    with generation_lock:
        assert reviewed.summarize("study")["available"] is False
    assert len(calls) == 1 and not generation_lock.locked()


def test_credentials_and_invalid_card_output_fail_closed(monkeypatch):
    calls = []
    def chat(*a, **kw):
        calls.append(1)
        return '{"cards":[{"question":"q","answer":"a","extra":"bad"}]}', "synthetic"
    monkeypatch.setattr(local_model, "chat", chat)
    assert reviewed.summarize("password=PRIVATE_SECRET_MARKER")["available"] is False
    assert not calls
    assert reviewed.flashcards("study")["available"] is False


def test_xml_report_never_scans_and_rejects_dtd(client):
    xml = '<nmaprun><host><address addr="PRIVATE_MARKER"/><ports><port><state state="open"/></port></ports></host></nmaprun>'
    result = client.post("/tools/pentest.report/run", json={"xml": xml}).json()["result"]
    assert result["hosts_in_document"] == 1 and result["port_states"] == {"open": 1}
    assert not result["scan_executed"] and "PRIVATE_MARKER" not in json.dumps(result)
    assert reviewed.report('<!DOCTYPE x [<!ENTITY a "evil">]><nmaprun/>')["available"] is False
    assert reviewed.report('<wrong/>')["available"] is False
    assert "PRIVATE_MARKER" not in json.dumps(reviewed.report('<nmaprun><host><ports><port><state state="PRIVATE_MARKER"/></port></ports></host></nmaprun>'))


def test_models_allow_loopback_get_only_and_reject_redirect(monkeypatch):
    monkeypatch.setattr(settings, "LOCAL_MODEL_ENABLED", True)
    monkeypatch.setattr(settings, "OLLAMA_URL", "http://127.0.0.1:11434")
    calls = []
    class Response:
        status_code = 302
        def __enter__(self): return self
        def __exit__(self, *a): pass
    class Session:
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def get(self, url, **kw):
            assert self.trust_env is False
            calls.append((url, kw))
            return Response()
    monkeypatch.setattr(reviewed.requests, "Session", Session)
    assert reviewed.models()["available"] is False
    assert calls[0][1]["allow_redirects"] is False
    monkeypatch.setattr(settings, "OLLAMA_URL", "http://untrusted.invalid:11434")
    assert reviewed.models()["available"] is False and len(calls) == 1


def test_database_summaries_have_no_goals_or_photo_identifiers(client):
    for key in ("ai.metrics", "ai.queue", "automation.tasks", "homelab.immich"):
        result = client.post(f"/tools/{key}/run", json={})
        assert result.status_code == 200 and result.json()["result"]["available"] is True
        assert not {"goal", "album_id", "asset_id", "path"}.intersection(result.json()["result"])
