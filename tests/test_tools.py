from unittest.mock import patch

import pytest

from core.config import settings


@pytest.mark.parametrize("tool_id", ["system.snapshot", "storage.snapshot", "memory.status"])
def test_read_only_tools_do_not_use_network_or_shell(client, tool_id):
    with patch("requests.Session", side_effect=AssertionError("No network")), \
         patch("subprocess.run", side_effect=AssertionError("No commands")), \
         patch("os.system", side_effect=AssertionError("No shell")):
        response = client.post(f"/tools/{tool_id}/run", json={})
    assert response.status_code == 200
    assert response.json()["read_only"] is True
    assert response.json()["classification"] == "internal"
    assert response.json()["external_delegation"] is False


def test_no_arbitrary_commands_paths_or_extra_args(client):
    assert client.post("/tools/shell/run", json={}).status_code == 404
    assert client.post("/tools/storage.snapshot/run", json={"path": "C:/private"}).status_code == 422
    assert client.post("/tools/system.snapshot/run", json={"command": "anything"}).status_code == 422


def test_plan_stops_on_unknown_capability_or_excess_budget(client):
    response = client.post("/tools/plan", json={"tools": ["system.snapshot", "unknown"]})
    assert response.json()["status"] == "needs_capability"
    assert response.json()["steps"] == []
    assert client.post("/tools/plan", json={"tools": ["system.snapshot"] * 6}).status_code == 422
    plan = client.post("/tools/plan", json={"tools": ["system.snapshot", "memory.status"]}).json()
    assert plan["budget"] == {"max_local_calls": 2, "max_external_calls": 0}
    assert plan["executed"] is False


def test_tools_do_not_return_host_identifiers_or_paths(client):
    for item in client.get("/tools").json():
        if item["id"].startswith("backup."):
            continue  # Backup tools legitimately report paths
        if item.get("arguments_schema", {}).get("required"):
            assert client.post(f"/tools/{item['id']}/run", json={}).status_code == 422
            continue
        with patch("core.toolbox.reviewed_tools.command", side_effect=OSError()), patch("core.toolbox.reviewed_tools.ollama", side_effect=ValueError()):
            data = client.post(f"/tools/{item['id']}/run", json={}).json()["result"]
        assert not {"hostname", "username", "path", "ip", "password", "key"}.intersection(data)


def test_memory_status_preserves_index(client, tmp_path, monkeypatch):
    (tmp_path / "90-Config").mkdir()
    index = tmp_path / "90-Config/memoria.sqlite"
    index.write_bytes(b"synthetic-marker")
    monkeypatch.setattr(settings, "SECOND_BRAIN_ROOT", str(tmp_path))
    result = client.post("/tools/memory.status/run", json={}).json()["result"]
    assert result["index_available"] is True
    assert index.read_bytes() == b"synthetic-marker"


def test_tool_results_cannot_be_attached_to_public_task(client):
    result = client.post("/tools/system.snapshot/run", json={}).json()
    assert client.post("/delegations", json={"topic": "queue_design", "tool_result": result}).status_code == 422
