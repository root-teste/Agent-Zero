from datetime import timedelta
import hashlib

from core import database, models
from core.ops import queue_service
from core.clock import utc_now
from core.config import settings


def queued(client, monkeypatch):
    monkeypatch.setattr(settings, "EXECUTION_ENABLED", True)
    script = client.post("/scripts/", json={"name": "snapshot-test", "content": "print('original')"}).json()
    job = client.post(f"/run/{script['id']}", json={"args": {"count": 2}}).json()
    return script, job


def claim(client, worker="worker-a"):
    response = client.post("/agent/jobs/claim", json={"worker_id": worker})
    assert response.status_code == 200, response.text
    return response.json()


def credentials(lease):
    return {"worker_id": lease["worker_id"], "execution_token": lease["execution_token"]}


def test_queued_payload_is_fixed_even_if_script_changes(client, monkeypatch):
    script, job = queued(client, monkeypatch)
    assert client.patch(f"/scripts/{script['id']}", json={"content": "print('changed')"}).status_code == 200
    lease = claim(client)
    assert lease["script_content"] == "print('original')"
    assert lease["run_args"] == {"count": 2}
    with database.SessionLocal() as db:
        record = db.get(models.JobExecution, job["id"])
        assert record.token_digest == hashlib.sha256(lease["execution_token"].encode()).hexdigest()
        assert record.token_digest != lease["execution_token"]
    assert "execution_token" not in client.get("/jobs").text


def test_worker_and_token_required_for_heartbeat_and_report(client, monkeypatch):
    _, job = queued(client, monkeypatch)
    lease = claim(client)
    heartbeat = f"/agent/jobs/{job['id']}/heartbeat"
    assert client.post(heartbeat, json={**credentials(lease), "worker_id": "other"}).status_code == 403
    assert client.post(heartbeat, json={**credentials(lease), "execution_token": "x" * 43}).status_code == 403
    assert client.post(heartbeat, json=credentials(lease)).status_code == 200
    report = {**credentials(lease), "status": "success", "finished_at": utc_now().isoformat()}
    assert client.post(f"/agent/jobs/{job['id']}/report", json={**report, "worker_id": "other"}).status_code == 403
    assert client.post(f"/agent/jobs/{job['id']}/report", json=report).status_code == 200
    assert client.post(heartbeat, json=credentials(lease)).status_code == 409


def test_expired_lease_cannot_be_revived_or_reexecuted(client, monkeypatch):
    _, job = queued(client, monkeypatch)
    lease = claim(client)
    with database.SessionLocal() as db:
        db.get(models.JobExecution, job["id"]).lease_until = utc_now() - timedelta(seconds=1)
        db.commit()
    assert client.get("/operations/status").json()["expired_running"] == 1
    assert client.post(f"/agent/jobs/{job['id']}/heartbeat", json=credentials(lease)).status_code == 409
    report = {**credentials(lease), "status": "success", "finished_at": utc_now().isoformat()}
    assert client.post(f"/agent/jobs/{job['id']}/report", json=report).status_code == 409
    result = client.post("/operations/reconcile").json()
    assert result["expired_uncertain"] == 1
    assert result["automatically_requeued"] == 0
    assert client.get("/jobs").json()[0]["status"] == "uncertain"
    assert client.post("/agent/jobs/claim").status_code == 404


def test_legacy_jobs_quarantined_without_changing_script(client):
    with database.SessionLocal() as db:
        script = models.Script(name="legacy", content="pass")
        db.add(script)
        db.flush()
        db.add(models.Job(script_id=script.id, status="pending", run_args={}))
        db.commit()
    result = client.post("/operations/reconcile").json()
    assert result["legacy_needs_review"] == 1
    assert client.get("/jobs").json()[0]["status"] == "needs_review"
    assert client.get("/scripts/").json()[0]["content"] == "pass"


def test_tampered_snapshot_is_not_executed(client, monkeypatch):
    _, job = queued(client, monkeypatch)
    with database.SessionLocal() as db:
        record = db.get(models.JobExecution, job["id"])
        record.payload = {**record.payload, "content": "changed"}
        db.commit()
    assert client.post("/agent/jobs/claim").status_code == 409
    assert client.get("/jobs").json()[0]["status"] == "failed"


def test_restart_reconciles_expired_jobs_without_requeue(client, monkeypatch):
    _, job = queued(client, monkeypatch)
    claim(client)
    with database.SessionLocal() as db:
        db.get(models.JobExecution, job["id"]).lease_until = utc_now() - timedelta(seconds=1)
        db.commit()
    from fastapi.testclient import TestClient
    from core.main import app
    with TestClient(app) as restarted:
        result = restarted.get("/jobs", headers={"x-api-key": settings.API_KEY}).json()
        assert result[0]["status"] == "uncertain"


def test_scheduler_pauses_when_previous_effect_is_uncertain(client, monkeypatch):
    script, job = queued(client, monkeypatch)
    client.patch(f"/scripts/{script['id']}", json={"is_scheduled": True, "schedule_interval": 1})
    with database.SessionLocal() as db:
        db.get(models.Job, job["id"]).status = "uncertain"
        db.commit()
    from core.ops.scheduler_service import check_scheduled_scripts
    check_scheduled_scripts()
    assert len(client.get("/jobs").json()) == 1


def test_restart_marks_unconfirmed_delegation_uncertain(client):
    item = client.post("/delegations", json={"topic": "queue_design"}).json()
    with database.SessionLocal() as db:
        db.get(models.PublicDelegation, item["id"]).status = "running"
        db.commit()
        result = queue_service.reconcile(db, restart=True)
        assert result["interrupted_delegations"] == 1
    assert client.get("/delegations").json()[0]["status"] == "uncertain"
    assert client.post(f"/delegations/{item['id']}/dispatch").status_code == 409


def test_malformed_snapshot_fails_cleanly(client, monkeypatch):
    _, job = queued(client, monkeypatch)
    with database.SessionLocal() as db:
        record = db.get(models.JobExecution, job["id"])
        record.payload = {"content": "pass"}
        record.payload_digest = queue_service.digest(record.payload)
        db.commit()
    assert client.post("/agent/jobs/claim").status_code == 409
