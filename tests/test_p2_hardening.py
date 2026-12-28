"""P2: erros genéricos, TLS verificado, limites de listagem e rate limit uniforme."""
from types import SimpleNamespace

import pytest
import requests

from core.ops import backup
from core.brain import brain_notes
from core.lab import homelab_tools, network_memory, node_ssh
from core.media import observation, transcribe_tools
from core.guard import rate_limiter
from core.recon import security_tools, wazuh
from core.toolbox import tools
from core.config import settings


def _response(status=200, payload=None):
    return SimpleNamespace(status_code=status, json=lambda: payload if payload is not None else {})


def test_legacy_wazuh_tls_requires_ca_or_explicit_insecure_opt_in(monkeypatch):
    monkeypatch.setattr(settings, "WAZUH_API_CA", "")
    monkeypatch.setattr(settings, "WAZUH_API_INSECURE_TLS", False)
    calls = []
    monkeypatch.setattr(homelab_tools.requests, "post", lambda *a, **k: calls.append(k))
    monkeypatch.setattr(homelab_tools, "secret_value", lambda name: "synthetic")
    result = homelab_tools.homelab_wazuh_stats()
    assert result["available"] is False and calls == []
    assert "WAZUH_API_CA" in result["error"]


def test_legacy_wazuh_tls_uses_configured_ca_and_can_opt_in(monkeypatch):
    monkeypatch.setattr(settings, "WAZUH_API_CA", "/etc/ssl/private-ca.pem")
    monkeypatch.setattr(settings, "WAZUH_API_INSECURE_TLS", False)
    monkeypatch.setattr(homelab_tools, "secret_value", lambda name: "synthetic")
    seen = []
    responses = [
        _response(200, {"data": {"token": "tok"}}),
        _response(200, {"data": {"affected_items": [{"version": "4.10", "type": "manager", "max_agents": 10}]}}),
        _response(200, {"data": {"affected_items": [{"status": "active"}, {"status": "disconnected"}]}}),
    ]
    monkeypatch.setattr(homelab_tools.requests, "post", lambda *a, **k: seen.append(k["verify"]) or responses[0])
    monkeypatch.setattr(homelab_tools.requests, "get", lambda *a, **k: seen.append(k["verify"]) or responses.pop(1))
    result = homelab_tools.homelab_wazuh_stats()
    assert result["available"] is True and seen == ["/etc/ssl/private-ca.pem"] * 3
    monkeypatch.setattr(settings, "WAZUH_API_CA", "")
    monkeypatch.setattr(settings, "WAZUH_API_INSECURE_TLS", True)
    assert homelab_tools._wazuh_tls_verify() is False


def test_legacy_nextcloud_survives_ocs_connection_failure_without_leaking(monkeypatch):
    def fake_get(url, **kwargs):
        if url.endswith("/status.php"):
            return _response(200, {"versionstring": "30", "installed": True})
        raise requests.ConnectionError("C:\\secret\\ocs-token")

    monkeypatch.setattr(homelab_tools.requests, "get", fake_get)
    monkeypatch.setattr(homelab_tools, "secret_value", lambda name: "synthetic")
    result = homelab_tools.homelab_nextcloud_stats()
    assert result["available"] is True and result["api_access"] == "limited"
    assert "secret" not in str(result)


def test_security_certificate_error_does_not_leak_internal_details(monkeypatch):
    def unavailable(*args, **kwargs):
        raise OSError("C:\\secret\\cert-store.pem")

    monkeypatch.setattr(security_tools.socket, "create_connection", unavailable)
    result = security_tools._check_certificate("notas.local", 443)
    assert result["status"] == "error"
    assert "secret" not in result["error"] and result["error"] == "Falha ao verificar o certificado (OSError)."


def test_transcribe_errors_are_generic(monkeypatch, tmp_path):
    monkeypatch.setenv("MCP_TRANSCRIBE_DIR", str(tmp_path))
    (tmp_path / "audio.wav").write_bytes(b"RIFF-synthetic")

    def invalid(*args, **kwargs):
        raise observation.InvalidMedia("C:\\secret\\whisper-bin")

    monkeypatch.setattr(observation, "transcribe", invalid)
    result = transcribe_tools.transcribe("audio.wav")
    assert result["error"] == "Áudio inválido (use WAV PCM 16 bit)."
    assert "secret" not in str(result)

    def unavailable(*args, **kwargs):
        raise observation.AudioUnavailable("C:\\secret\\model.bin")

    monkeypatch.setattr(observation, "transcribe", unavailable)
    result = transcribe_tools.transcribe("audio.wav")
    assert result["error"] == "Motor de transcrição indisponível."
    assert "secret" not in str(result)


def test_ssh_transport_errors_do_not_expose_os_error_details(monkeypatch):
    monkeypatch.setattr(node_ssh.shutil, "which", lambda name: "/usr/bin/ssh")
    def failed(*args, **kwargs):
        raise OSError("C:\\secret\\ssh.exe not found")
    monkeypatch.setattr(node_ssh.subprocess, "run", failed)
    result = node_ssh.run("reader@10.20.0.50", ["true"])
    assert result["status"] == "failed"
    assert "secret" not in result["stderr"]
    assert result["stderr"] == "falha ao executar ssh (OSError)"


def test_backup_status_hides_local_directory(monkeypatch):
    monkeypatch.setattr(backup, "list_backups", lambda: [{"name": "agent-zero-test.db", "size_bytes": 1}])
    monkeypatch.setattr(backup, "backup_directory", lambda: (_ for _ in ()).throw(AssertionError("não expor")))
    result = tools.backup_status()
    assert result == {"available": 1, "backups": [{"name": "agent-zero-test.db", "size_bytes": 1}]}


def test_router_errors_do_not_leak_domain_exception_text(client, monkeypatch):
    monkeypatch.setattr(brain_notes, "stats", lambda: (_ for _ in ()).throw(
        brain_notes.BrainUnavailable("C:\\secret\\brain-path")))
    response = client.get("/brain/stats")
    assert response.status_code == 503 and "secret" not in response.text

    monkeypatch.setattr(wazuh, "snapshot", lambda: (_ for _ in ()).throw(
        wazuh.WazuhUnavailable("C:\\secret\\wazuh-path")))
    response = client.get("/wazuh/status")
    assert response.status_code == 503 and "secret" not in response.text


def test_network_memory_database_errors_are_generic(monkeypatch):
    import sqlite3
    monkeypatch.setattr(network_memory, "_connect", lambda: (_ for _ in ()).throw(
        sqlite3.OperationalError("C:\\secret\\network.sqlite")))
    for result in (network_memory.inventory(), network_memory.route("vm-sv1")):
        assert result["available"] is False and "secret" not in str(result)
        assert result["error"] == "Memória de rede indisponível."


@pytest.mark.parametrize("path", [
    "/notes/", "/tasks/", "/scripts/", "/operations/status", "/delegations/templates",
    "/tools", "/agent-schedules", "/objectives", "/brain/stats", "/wazuh/config",
    "/network/inventory",
])
def test_general_rate_limit_is_applied_to_every_router(client, monkeypatch, path):
    monkeypatch.setattr(rate_limiter.general_limiter, "_max_requests", 1)
    first = client.get(path)
    second = client.get(path)
    assert first.status_code != 429
    assert second.status_code == 429


def test_memory_search_is_rate_limited(client, monkeypatch):
    monkeypatch.setattr(rate_limiter.general_limiter, "_max_requests", 1)
    first = client.post("/memory/search", json={"query": "synthetic"})
    second = client.post("/memory/search", json={"query": "synthetic"})
    assert first.status_code != 429
    assert second.status_code == 429


def test_agent_router_is_rate_limited_after_execution_gate(client, monkeypatch):
    monkeypatch.setattr(rate_limiter.general_limiter, "_max_requests", 1)
    monkeypatch.setattr(settings, "EXECUTION_ENABLED", True)
    first = client.post("/agent/jobs/claim")
    second = client.post("/agent/jobs/claim")
    assert first.status_code != 429 and second.status_code == 429


@pytest.mark.parametrize("path", [
    "/scripts/?limit=0", "/scripts/?limit=201", "/scripts/?skip=-1",
    "/jobs?limit=0", "/jobs?limit=201",
    "/tasks/?limit=0", "/tasks/?limit=201", "/projects/?skip=-1",
])
def test_listing_limits_are_bounded(client, path):
    assert client.get(path).status_code == 422
