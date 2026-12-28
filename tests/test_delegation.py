from concurrent.futures import ThreadPoolExecutor
import json
import threading
from unittest.mock import MagicMock, patch

import pytest

from core.session import delegation, public_agent
from core import models
from core.config import settings
from core.database import SessionLocal


@pytest.fixture
def destination(monkeypatch):
    monkeypatch.setattr(settings, "EXTERNAL_SPECIALIST_ENABLED", True)
    monkeypatch.setattr(settings, "PUBLIC_DELEGATION_ENABLED", True)
    monkeypatch.setattr(settings, "PUBLIC_AGENT_URL", "https://provider.example/v1/chat/completions")
    monkeypatch.setattr(settings, "PUBLIC_AGENT_MODEL", "synthetic-model")
    monkeypatch.setattr(settings, "PUBLIC_AGENT_KEY", "synthetic-credential")


def prepared(client):
    response = client.post("/delegations", json={"topic": "queue_design"})
    assert response.status_code == 200, response.text
    return response.json()


def approved(client):
    item = prepared(client)
    response = client.post(f"/delegations/{item['id']}/approve", json={"packet_digest": item["packet_digest"]})
    assert response.status_code == 200
    return response.json()


@pytest.mark.parametrize("extra", [
    {"prompt": "private-marker"}, {"sources": ["private-marker"]},
    {"conversation_id": 1}, {"note_id": 1}, {"classification": "public"},
    {"attachments": ["private-marker"]}, {"budget": 999}, {"url": "https://other.example"},
])
def test_private_context_fields_rejected_before_network(client, extra):
    with patch("requests.Session", side_effect=AssertionError("Network forbidden")):
        assert client.post("/delegations", json={"topic": "queue_design", **extra}).status_code == 422


def test_unknown_topic_and_language_are_not_free_text(client):
    assert client.post("/delegations", json={"topic": "private-marker"}).status_code == 422
    assert client.post("/delegations", json={"topic": "queue_design", "language": "private-marker"}).status_code == 422


def test_preview_approval_and_disabled_dispatch_never_use_private_sources(client, monkeypatch):
    monkeypatch.setattr(settings, "PUBLIC_DELEGATION_ENABLED", False)
    with patch("core.brain.memory.search", side_effect=AssertionError("No memory access")), \
         patch("core.llm.local_model.chat", side_effect=AssertionError("No private model")), \
         patch("requests.Session", side_effect=AssertionError("No network")):
        item = approved(client)
        assert item["packet"]["classification"] == "public"
        assert item["packet"]["budget"]["calls"] == 1
        assert client.post(f"/delegations/{item['id']}/dispatch").status_code == 403
        assert client.get("/delegations").json()[0]["status"] == "approved"


def test_packet_must_match_reviewed_catalog_even_with_new_digest(client, destination):
    item = approved(client)
    with SessionLocal() as db:
        row = db.get(models.PublicDelegation, item["id"])
        row.packet = {**row.packet, "objective": "private-marker"}
        row.packet_digest = delegation.digest(row.packet)
        db.commit()
    with patch("core.session.public_agent.send", side_effect=AssertionError("must not send")):
        assert client.post(f"/delegations/{item['id']}/dispatch").status_code == 409


def test_approval_requires_matching_digest_and_precedes_dispatch(client, destination):
    item = prepared(client)
    assert client.post(f"/delegations/{item['id']}/dispatch").status_code == 409
    assert client.post(f"/delegations/{item['id']}/approve", json={"packet_digest": "0" * 64}).status_code == 409


def test_completed_dispatch_is_idempotent_and_cannot_be_reapproved(client, destination):
    item = approved(client)
    with patch("core.session.public_agent.send", return_value={"answer": "synthetic", "limits": [], "trust": "untrusted", "executed": False}) as send:
        first = client.post(f"/delegations/{item['id']}/dispatch")
        second = client.post(f"/delegations/{item['id']}/dispatch")
    assert first.json()["status"] == second.json()["status"] == "completed"
    assert send.call_count == 1
    assert client.post(f"/delegations/{item['id']}/approve", json={"packet_digest": item["packet_digest"]}).status_code == 409


def test_uncertain_result_never_retried(client, destination):
    item = approved(client)
    with patch("core.session.public_agent.send", side_effect=public_agent.DelegationUnavailable("synthetic")) as send:
        assert client.post(f"/delegations/{item['id']}/dispatch").json()["status"] == "uncertain"
        assert client.post(f"/delegations/{item['id']}/dispatch").status_code == 409
        assert send.call_count == 1


def test_concurrent_dispatch_sends_once(client, destination):
    item = approved(client)
    entered = threading.Event()
    release = threading.Event()
    def answer(*args):
        entered.set()
        assert release.wait(5)
        return {"answer": "synthetic", "limits": [], "trust": "untrusted", "executed": False}
    from core.routers.delegation import dispatch
    from fastapi import HTTPException
    def run():
        with SessionLocal() as db:
            try:
                return dispatch(item["id"], db)["status"]
            except HTTPException as exc:
                return exc.status_code
    with patch("core.session.public_agent.send", side_effect=answer) as send, ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(run)
        assert entered.wait(5)
        second = pool.submit(run)
        try:
            assert second.result(timeout=5) == 409
        finally:
            release.set()
        assert first.result(timeout=5) == "completed"
        assert send.call_count == 1


def mock_transport(message=None, status=200, chunks=None):
    session = MagicMock()
    response = MagicMock(status_code=status)
    session.__enter__.return_value = session
    session.post.return_value.__enter__.return_value = response
    body = {"choices": [{"message": message or {"content": json.dumps({"answer": "synthetic", "limits": []})}}]}
    response.iter_content.return_value = chunks if chunks is not None else [json.dumps(body).encode()]
    return session, response


def test_transport_sends_only_canonical_public_packet(destination):
    packet = delegation.build_packet(delegation.PublicTask(topic="queue_design"))
    session, _ = mock_transport()
    with patch("core.session.public_agent.requests.Session", return_value=session):
        result = public_agent.send(packet, delegation.digest(packet))
    kwargs = session.post.call_args.kwargs
    assert json.loads(kwargs["json"]["messages"][1]["content"]) == packet
    assert kwargs["allow_redirects"] is False
    assert kwargs["timeout"] == (3, 60)
    assert kwargs["stream"] is True
    assert session.trust_env is False
    assert "synthetic-credential" not in json.dumps(kwargs["json"])
    assert result["trust"] == "untrusted" and result["executed"] is False


@pytest.mark.parametrize("url", ["http://provider.example/v1/chat/completions", "https://provider.example/v1/chat/completions?private=marker", "https://secret@provider.example/v1/chat/completions", "https://provider.example/other"])
def test_invalid_destination_never_contacts_network(destination, monkeypatch, url):
    monkeypatch.setattr(settings, "PUBLIC_AGENT_URL", url)
    with patch("requests.Session", side_effect=AssertionError("must not contact")):
        with pytest.raises(public_agent.DelegationUnavailable):
            public_agent.validate_destination()


@pytest.mark.parametrize("mode", ["redirect", "tool_call", "oversized", "invalid_json"])
def test_untrusted_responses_fail_closed(destination, mode):
    packet = delegation.build_packet(delegation.PublicTask(topic="security_report"))
    options = {"status": 302} if mode == "redirect" else {}
    if mode == "tool_call":
        options["message"] = {"content": "{}", "tool_calls": [{"name": "read_private_notes"}]}
    if mode == "oversized":
        options["chunks"] = [b"x" * 128_001]
    if mode == "invalid_json":
        options["chunks"] = [b"invalid"]
    session, _ = mock_transport(**options)
    with patch("requests.Session", return_value=session):
        with pytest.raises(public_agent.DelegationUnavailable):
            public_agent.send(packet, delegation.digest(packet))


def test_delegation_requires_authentication(client):
    client.headers.clear()
    assert client.post("/delegations", json={"topic": "queue_design"}).status_code == 401
