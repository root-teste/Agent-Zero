from unittest.mock import patch

import pytest

from core.session import delegation, public_agent
from core.config import settings


def test_routing_never_reads_private_context_or_contacts_network(client, monkeypatch):
    monkeypatch.setattr(settings, "LOCAL_MODEL_ENABLED", False)
    with patch("requests.Session", side_effect=AssertionError("No network")), patch(
        "core.brain.memory.search", side_effect=AssertionError("No memory access")
    ):
        routine = client.post("/orchestration/route", json={"kind": "routine"}).json()
        assert routine["route"] == "local_tool" and routine["executed"] is False
        for kind in ("private_reasoning", "complex_reasoning"):
            result = client.post("/orchestration/route", json={"kind": kind}).json()
            assert result["state"] == "waiting_local_model"
            assert result["private_export"] is False
        public = client.post("/orchestration/route", json={
            "kind": "complex_reasoning", "public_task": {"topic": "queue_design"}
        }).json()
        assert public["state"] == "blocked"
        assert delegation.verify_packet(public["packet"], public["packet_digest"])


@pytest.mark.parametrize("extra", [
    {"prompt": "private-marker"}, {"classification": "public"},
    {"sources": ["private-marker"]}, {"local_available": True},
    {"public_task": {"topic": "queue_design", "prompt": "private-marker"}},
])
def test_route_does_not_accept_private_payload_or_client_policy(client, extra):
    assert client.post("/orchestration/route", json={"kind": "complex_reasoning", **extra}).status_code == 422


def test_routine_cannot_be_promoted_by_public_packet(client):
    assert client.post("/orchestration/route", json={
        "kind": "routine", "public_task": {"topic": "queue_design"}
    }).status_code == 422


def test_master_switch_blocks_legacy_transport_even_when_enabled(monkeypatch):
    monkeypatch.setattr(settings, "EXTERNAL_SPECIALIST_ENABLED", False)
    monkeypatch.setattr(settings, "PUBLIC_DELEGATION_ENABLED", True)
    packet = delegation.build_packet(delegation.PublicTask(topic="queue_design"))
    with patch("requests.Session", side_effect=AssertionError("No network")):
        with pytest.raises(public_agent.DelegationUnavailable):
            public_agent.send(packet, delegation.digest(packet))


def test_status_and_authentication(client):
    status = client.get("/orchestration/status")
    assert status.headers["cache-control"] == "no-store"
    assert status.json()["external_transport_enabled"] is False
    client.headers.clear()
    assert client.get("/orchestration/status").status_code == 401
    assert client.post("/orchestration/route", json={"kind": "routine"}).status_code == 401
