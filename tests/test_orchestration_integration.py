import json
from unittest.mock import patch

from core.session import delegation
from core.llm import local_model
from core import models
from core.database import SessionLocal
from tests.test_objectives_and_metrics import conversation, turn
from tests.test_agent_loop import scripted


def test_waiting_goal_survives_reconcile_and_requires_explicit_resume(client, monkeypatch):
    cid = conversation(client)
    with patch("core.llm.local_model.chat", side_effect=local_model.ModelUnavailable("private-marker")), \
         patch("core.session.public_agent.send", side_effect=AssertionError("No external fallback")):
        failed = turn(client, cid)
    assert failed.status_code == 503 and "private-marker" not in failed.text
    oid = failed.json()["detail"]["objective_id"]
    with SessionLocal() as db:
        from core.session import objectives
        assert objectives.reconcile(db) == 0
    detail = client.get(f"/objectives/{oid}").json()
    assert detail["status"] == "waiting_local_model"
    assert detail["routing"]["route"] == "local_model"
    assert detail["routing"]["automatic_fallback"] is False
    assert client.post(f"/objectives/{oid}/complete", json={"verified": True, "note": "No response yet"}).status_code == 409
    scripted(monkeypatch, ['{"answer":"Evidence for human review"}'])
    resumed = turn(client, cid, "continue", oid)
    assert resumed.status_code == 200
    assert resumed.json()["routing"]["private_export"] is False
    assert client.get(f"/objectives/{oid}").json()["status"] == "answered"
    assert len(client.get("/objectives").json()) == 1


def test_model_failure_after_evidence_requires_review(client, monkeypatch):
    calls = iter([('{"tool":"time.status"}', "synthetic")])
    def fail_after_read(*args, **kwargs):
        try:
            return next(calls)
        except StopIteration:
            raise local_model.ModelUnavailable()
    monkeypatch.setattr(local_model, "chat", fail_after_read)
    failed = turn(client, conversation(client))
    oid = failed.json()["detail"]["objective_id"]
    detail = client.get(f"/objectives/{oid}").json()
    assert detail["status"] == "needs_review" and len(detail["events"]) == 1


def test_paperclip_preview_is_stable_public_and_never_sent(client):
    cid = conversation(client)
    client.post("/objectives", json={"conversation_id": cid, "goal": "private-marker", "criterion": "private criterion"})
    item = client.post("/delegations", json={"topic": "queue_design"}).json()
    with patch("requests.Session", side_effect=AssertionError("No network")), \
         patch("core.brain.memory.search", side_effect=AssertionError("No private context")):
        first = client.post("/orchestration/paperclip/preview", json={"delegation_id": item["id"]}).json()
        second = client.post("/orchestration/paperclip/preview", json={"delegation_id": item["id"]}).json()
    assert first == second and first["sent"] is False and first["connected"] is False
    envelope = first["envelope"]
    assert "private-marker" not in json.dumps(first)
    assert "delegation_id" not in envelope and "objective_id" not in envelope
    assert delegation.verify_packet(envelope["packet"], envelope["packet_digest"])
    assert envelope["execution_authority"] == "none"
    assert client.get("/delegations").json()[0]["status"] == "prepared"
    assert client.post("/orchestration/paperclip/preview", json={"delegation_id": item["id"], "goal": "private-marker"}).status_code == 422
    with SessionLocal() as db:
        row = db.get(models.PublicDelegation, item["id"])
        row.packet = {**row.packet, "objective": "private-marker"}
        row.packet_digest = delegation.digest(row.packet)
        db.commit()
    assert client.post("/orchestration/paperclip/preview", json={"delegation_id": item["id"]}).status_code == 409
    client.headers.clear()
    assert client.post("/orchestration/paperclip/preview", json={"delegation_id": item["id"]}).status_code == 401
