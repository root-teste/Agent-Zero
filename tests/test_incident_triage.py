import copy
import json
from datetime import datetime, timedelta, timezone

import pytest

from core.session import agent_loop
from core.recon import incident_triage, wazuh
from core.llm import local_model
from core.toolbox import tools
from core.config import settings


NOW = datetime(2026, 11, 1, tzinfo=timezone.utc)


def sample():
    return {"available": True, "observed_at": NOW.isoformat(),
            "agents": [{"id": "001", "name": "private-name", "status": "disconnected"}],
            "manager": {"core_running": True, "core_not_running": []},
            "agent_counts": {"active": 999}}


def test_triage_uses_observed_evidence_not_global_counts_or_names():
    body = incident_triage.assess(sample(), NOW)
    assert body["status"] == "attention"
    assert body["counts_in_observed_scope"]["disconnected"] == 1
    assert body["counts_in_observed_scope"]["active"] == 0
    assert "private-name" not in json.dumps(body)
    assert body["executed_actions"] == [] and body["external_delegation"] is False


@pytest.mark.parametrize("age", [301, -31])
def test_stale_or_future_evidence_is_not_interpreted_as_current(age):
    data = sample()
    data["observed_at"] = (NOW - timedelta(seconds=age)).isoformat()
    assert incident_triage.assess(data, NOW)["available"] is False


@pytest.mark.parametrize("change", [
    {"available": False}, {"observed_at": "invalid"}, {"observed_at": "2026-11-01T00:00:00"},
    {"agents": [{"id": "001", "status": "active"}] * 2},
    {"agents": [{"id": "../../private", "status": "active"}]},
    {"agents": [{"id": "001", "status": "unexpected"}]},
    {"manager": {"core_running": True, "core_not_running": ["wazuh-db"]}},
    {"manager": {"core_running": "true", "core_not_running": []}},
    {"manager": {"core_running": False, "core_not_running": ["secret-command"]}},
])
def test_malformed_or_inconsistent_evidence_fails_closed(change):
    data = sample()
    data.update(change)
    assert incident_triage.assess(data, NOW)["status"] == "unknown"


def test_empty_inventory_and_active_agent_do_not_prove_healthy_systems():
    data = sample()
    data["agents"] = []
    assert incident_triage.assess(data, NOW)["status"] == "unknown"
    data["agents"] = [{"id": "001", "status": "active"}]
    body = incident_triage.assess(data, NOW)
    assert body["status"] == "no_findings_in_observed_scope"
    assert body["inventory_completeness"] == "not_confirmed"
    assert body["alerts_evaluated"] is False and body["vulnerabilities_evaluated"] is False


def test_manager_failure_is_prioritized_and_large_results_are_bounded():
    data = sample()
    data["manager"] = {"core_running": False, "core_not_running": ["wazuh-db"]}
    data["agents"] = [{"id": f"{n:03}", "status": "disconnected"} for n in range(1, 501)]
    original = copy.deepcopy(data)
    body = incident_triage.assess(data, NOW)
    assert body["findings"][0]["priority"] == "high"
    assert body["finding_count"] == 501 and len(body["findings"]) == 10
    assert body["findings_truncated"] is True
    assert len(json.dumps(body, ensure_ascii=False)) < agent_loop.MAX_TOOL_RESULT_CHARS
    assert data == original


def test_api_and_tool_share_triage_and_require_auth(client, monkeypatch):
    monkeypatch.setattr(settings, "WAZUH_ENABLED", True)
    data = sample()
    data["observed_at"] = datetime.now(timezone.utc).isoformat()
    monkeypatch.setattr(wazuh, "snapshot", lambda: data)
    api = client.get("/wazuh/triage")
    assert api.status_code == 200 and api.json()["status"] == "attention"
    tool = client.post("/tools/wazuh.triage/run", json={}).json()
    assert tool["read_only"] is True and tool["result"] == api.json()
    assert client.post("/tools/wazuh.triage/run", json={"command": "restart"}).status_code == 422
    assert client.post("/delegations", json={"topic": "queue_design", "tool_result": api.json()}).status_code == 422
    client.headers.pop("x-api-key")
    assert client.get("/wazuh/triage").status_code == 401


def test_unavailable_connector_returns_no_invented_diagnosis(client, monkeypatch):
    def unavailable():
        raise wazuh.WazuhUnavailable("private-error-and-path")
    monkeypatch.setattr(wazuh, "snapshot", unavailable)
    body = client.get("/wazuh/triage").json()
    assert body["available"] is False and body["findings"] == []
    assert "private-error" not in json.dumps(body)


def test_model_can_request_triage_without_write_or_delegation(monkeypatch):
    monkeypatch.setattr(settings, "WAZUH_ENABLED", True)
    data = sample()
    data["observed_at"] = datetime.now(timezone.utc).isoformat()
    monkeypatch.setattr(wazuh, "snapshot", lambda: data)
    replies = iter(['{"tool":"wazuh.triage"}', '{"answer":"Há uma lacuna de monitorização a verificar."}'])
    monkeypatch.setattr(local_model, "chat", lambda *a, **k: (next(replies), "synthetic"))
    answer, _, steps, proposals = agent_loop.run([{"role": "user", "content": "Faz a triagem"}])
    assert "lacuna" in answer and steps[0]["tool_id"] == "wazuh.triage" and proposals == []
