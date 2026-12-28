import json
from unittest.mock import Mock, patch

import pytest

from core.recon import wazuh
from core.config import settings

AGENTS = """Wazuh agent_control. List of available agents:
   ID: 000, Name: manager (server), IP: 127.0.0.1, Active/Local
   ID: 001, Name: host-a, IP: any, Active
   ID: 002, Name: host-b, IP: any, Disconnected
"""
MANAGER = "\n".join(f"{name} is running..." for name in sorted(wazuh.CORE_COMPONENTS)) + "\nwazuh-clusterd not running...\n"


@pytest.fixture
def configured(monkeypatch):
    monkeypatch.setattr(settings, "WAZUH_ENABLED", True)
    monkeypatch.setattr(settings, "WAZUH_LEGACY_SSH_ENABLED", True)
    monkeypatch.setattr(settings, "WAZUH_SSH_TARGET", "reader@10.20.50.2")
    monkeypatch.setattr(settings, "WAZUH_VM_ID", "123")
    monkeypatch.setattr(settings, "WAZUH_CONTAINER", "wazuh.manager")


def test_snapshot_distinguishes_agents_core_and_scope(configured):
    with patch("core.recon.wazuh.query", side_effect=[AGENTS, MANAGER]):
        result = wazuh.snapshot()
    assert len(result["agents"]) == 2
    assert result["agent_counts"]["disconnected"] == 1
    assert result["manager"]["core_running"] is True
    assert result["manager"]["other_not_running"] == ["wazuh-clusterd"]
    assert not result["alerts_evaluated"] and not result["vulnerabilities_evaluated"]
    assert result["external_delegation"] is False
    text = wazuh.answer(result)
    assert "host-b" in text and "desligado" in text and "não prova" in text


def test_query_has_fixed_read_only_commands_and_verified_ssh(configured):
    response = Mock(returncode=0, stdout=json.dumps({"exitcode": 0, "exited": 1, "out-data": AGENTS}))
    with patch("core.recon.wazuh.subprocess.run", return_value=response) as run:
        assert wazuh.query("agents") == AGENTS
        args = run.call_args.args[0]
        assert "StrictHostKeyChecking=yes" in args and "BatchMode=yes" in args
        assert args[-2:] == ["/var/ossec/bin/agent_control", "-l"]
        assert run.call_args.kwargs["shell"] is False
        assert run.call_args.kwargs["timeout"] == 15


@pytest.mark.parametrize("target", ["reader@10.20.50.2;whoami", "reader@host-alias", "reader@8.8.8.8", "-proxy@10.20.50.2"])
def test_destination_cannot_inject_commands(configured, monkeypatch, target):
    monkeypatch.setattr(settings, "WAZUH_SSH_TARGET", target)
    with patch("core.recon.wazuh.subprocess.run", side_effect=AssertionError("must not run")):
        with pytest.raises(wazuh.WazuhUnavailable):
            wazuh.query("agents")


def test_unknown_operation_and_truncated_result_fail_closed(configured):
    with pytest.raises(wazuh.WazuhUnavailable):
        wazuh.query("restart")
    response = Mock(returncode=0, stdout=json.dumps({"exitcode": 0, "exited": 1, "out-data": AGENTS, "out-truncated": 1}))
    with patch("core.recon.wazuh.subprocess.run", return_value=response):
        with pytest.raises(wazuh.WazuhUnavailable):
            wazuh.query("agents")


def test_manager_exit_one_is_parsed_not_treated_as_all_failed(configured):
    response = Mock(returncode=0, stdout=json.dumps({"exitcode": 1, "exited": 1, "out-data": MANAGER}))
    with patch("core.recon.wazuh.subprocess.run", return_value=response):
        assert wazuh.parse_manager(wazuh.query("manager"))["core_running"] is True


def test_incomplete_output_is_not_reported_as_healthy():
    with pytest.raises(wazuh.WazuhUnavailable):
        wazuh.parse_agents("unavailable")
    with pytest.raises(wazuh.WazuhUnavailable):
        wazuh.parse_manager("wazuh-apid is running...")


def test_chat_uses_live_source_without_memory_or_any_model(client, configured):
    cid = client.post("/chat/conversations", json={"title": "Synthetic"}).json()["id"]
    with patch("core.brain.memory.search", side_effect=AssertionError("no notes")), \
         patch("core.llm.local_model.chat", side_effect=AssertionError("no model")), \
         patch("core.recon.wazuh.query", side_effect=[AGENTS, MANAGER]):
        response = client.post(f"/chat/conversations/{cid}/messages", json={"content": "qual estado de nossos sistemas de acordo com a wazuh?", "use_memory": True})
    assert response.status_code == 200
    assert response.json()["model"] == "connector:wazuh.status"
    assert response.json()["sources"][0]["source_type"] == "live_connector"
    assert "host-b" in response.json()["content"]
    assert len(client.get(f"/chat/conversations/{cid}").json()["messages"]) == 2


def test_unavailable_wazuh_does_not_fall_back_to_historical_claim(client):
    cid = client.post("/chat/conversations", json={}).json()["id"]
    with patch("core.llm.local_model.chat", side_effect=AssertionError("no model")):
        response = client.post(f"/chat/conversations/{cid}/messages", json={"content": "Wazuh status dos agentes"})
    assert response.status_code == 200
    assert response.json()["sources"] == []
    assert "não está disponível" in response.json()["content"]


def test_lab_does_not_receive_internal_telemetry(client, configured):
    cid = client.post("/chat/conversations", json={"profile": "lab"}).json()["id"]
    with patch("core.recon.wazuh.snapshot", side_effect=AssertionError("no internal data")):
        response = client.post(f"/chat/conversations/{cid}/messages", json={"content": "Wazuh estado dos sistemas"})
    assert "conversa Geral" in response.json()["content"]
    assert response.json()["sources"] == []


def test_public_delegation_never_accepts_telemetry(client, configured):
    with patch("core.recon.wazuh.query", side_effect=[AGENTS, MANAGER]):
        data = client.post("/tools/wazuh.status/run", json={}).json()
    assert data["classification"] == "internal"
    assert client.post("/delegations", json={"topic": "queue_design", "wazuh": data}).status_code == 422


def test_documentation_question_is_not_routed_as_live_status():
    assert not wazuh.wants_status("Como instalar a Wazuh?")
    assert wazuh.wants_status("Como está a saúde dos sistemas na Wazuh?")
