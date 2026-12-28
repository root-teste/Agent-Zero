import ast
from pathlib import Path
from unittest.mock import patch

import pytest

from core.toolbox import tools
from core.guard import private_connections


@pytest.mark.parametrize("tool_id,effect", [("pentest.scan", "active_network"),
    ("pentest.port_check", "active_network"), ("comm.notifications", "communication")])
def test_active_and_communication_tools_cannot_run_as_reads(client, monkeypatch, tool_id, effect):
    def forbidden():
        raise AssertionError("Must not execute unreviewed integration")
    monkeypatch.setitem(tools.REGISTRY, tool_id, ("synthetic", forbidden))
    meta = next(item for item in client.get("/tools").json() if item["id"] == tool_id)
    assert not meta["read_only"] and not meta["available"] and meta["requires_approval"]
    assert meta["effect"] == effect and tool_id not in tools.AGENT_READ_TOOLS
    response = client.post(f"/tools/{tool_id}/run", json={})
    assert response.status_code == 200 and response.json()["result"]["available"] is False
    assert client.post("/tools/plan", json={"tools": [tool_id]}).json()["status"] == "needs_capability"


def test_direct_backup_route_cannot_bypass_approval(client):
    with patch("core.ops.backup.create_backup", side_effect=AssertionError("No write")):
        assert client.post("/tools/backup.create/run", json={}).status_code == 403
        assert client.post("/tools/plan", json={"tools": ["backup.create"]}).json()["status"] == "needs_capability"


def test_parameterized_tool_has_honest_schema_and_validates_before_execution(client, monkeypatch):
    monkeypatch.setitem(tools.REGISTRY, "learn.summarize", ("synthetic", lambda **kw: {"available": True, "summary": "synthetic"}))
    meta = next(item for item in client.get("/tools").json() if item["id"] == "learn.summarize")
    assert meta["arguments_schema"]["required"] == ["text"]
    assert meta["available"]
    assert client.post("/tools/learn.summarize/run", json={}).status_code == 422
    assert client.post("/tools/learn.summarize/run", json={"text": "synthetic", "max_tokens": 50}).json()["result"]["available"] is True
    assert client.post("/tools/learn.summarize/run", json={"text": "synthetic", "max_tokens": 100000}).status_code == 422
    assert client.post("/tools/learn.summarize/run", json={"text": "synthetic", "url": "forbidden"}).status_code == 422


def test_integration_sources_have_no_literal_credentials():
    for name in ("integrations/comm_tools.py", "lab/homelab_tools.py"):
        tree = ast.parse((Path(__file__).resolve().parents[1] / "core" / name).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Dict):
                for key, value in zip(node.keys, node.values):
                    if isinstance(key, ast.Constant) and str(key.value).lower() in {"api_access_token", "apikey", "secret", "password"}:
                        assert not (isinstance(value, ast.Constant) and isinstance(value.value, str) and value.value), f"Credential literal: {name}:{value.lineno}"
            if isinstance(node, ast.keyword) and node.arg == "auth" and isinstance(node.value, ast.Tuple):
                assert not isinstance(node.value.elts[1], ast.Constant), f"Credential literal: {name}:{node.lineno}"


def test_missing_vault_credential_fails_closed(monkeypatch):
    from core.guard.integration_secrets import secret_value
    monkeypatch.setattr(private_connections, "load", lambda name: {})
    with pytest.raises(private_connections.ConnectionUnavailable):
        secret_value("synthetic")


def test_network_and_processes_are_blocked_by_default():
    import socket
    import subprocess
    with pytest.raises(AssertionError):
        socket.getaddrinfo("example.invalid", 443)
    with socket.socket() as sock:
        with pytest.raises(AssertionError):
            sock.connect(("127.0.0.1", 9))
    with pytest.raises(AssertionError):
        subprocess.run(["must-not-run"])
