"""Evidence, recovery and bounded work; synthetic database, no remote systems."""
import pytest
from core.session import action_results, agent_loop, agent_schedules, agent_tasks
from core.ops import backup
from core.llm import local_model
from core import models
from core.toolbox import tools
from core.clock import utc_now
from core.database import SessionLocal


def schedule(tool="backup.create", state="active", last=None):
    with SessionLocal() as db:
        item = agent_schedules.propose(db, None, tool, "synthetic test", 15)
        agent_schedules.approve(db, item.id)
        item.status, item.last_status = state, last
        item.next_run_at = utc_now()
        db.commit()
        return item.id


def test_review_requires_acknowledgment_and_survives_next_occurrence(client, monkeypatch):
    sid = schedule("time.status", "paused", "uncertain")
    assert client.post(f"/agent-schedules/{sid}/resume").status_code == 409
    for acknowledgment in (False, "true", 1):
        assert client.post(f"/agent-schedules/{sid}/review", json={"effects_checked": acknowledgment, "note": "Verified locally"}).status_code == 422
    for body in ({"effects_checked": True, "note": "     "}, {"effects_checked": True, "note": "Verified locally", "resume": True}):
        assert client.post(f"/agent-schedules/{sid}/review", json=body).status_code == 422
    reviewed = client.post(f"/agent-schedules/{sid}/review", json={"effects_checked": True, "note": "Verified locally"})
    assert reviewed.json()["status"] == "paused"
    assert reviewed.json()["last_status"] == "reviewed"
    assert client.post(f"/agent-schedules/{sid}/review", json={"effects_checked": True, "note": "Duplicate review"}).status_code == 409
    assert client.post(f"/agent-schedules/{sid}/resume").status_code == 200
    monkeypatch.setattr(tools, "run", lambda *a: {"result": {"utc": "synthetic"}, "observed_at": "now"})
    agent_schedules.run_due(utc_now() + agent_schedules.timedelta(days=1))
    body = client.get(f"/agent-schedules/{sid}/reviews").json()
    assert body["classification"] == "private" and body["external_delegation"] is False
    assert [r["note"] for r in body["reviews"]] == ["Verified locally"]
    assert client.get("/agent-schedules/999999/reviews").status_code == 404
    client.headers.pop("x-api-key")
    assert client.get(f"/agent-schedules/{sid}/reviews").status_code == 401
    assert client.post(f"/agent-schedules/{sid}/review", json={"effects_checked": True, "note": "Verified locally"}).status_code == 401


@pytest.mark.parametrize("result,expected", [({"status": "failed"}, "failed"), ({"status": "skipped"}, "skipped"), ({"status": "ok"}, "uncertain"), ({"available": False}, "uncertain")])
def test_unconfirmed_writes_pause_recurrence(client, monkeypatch, result, expected):
    sid = schedule()
    calls = []
    monkeypatch.setattr(tools, "run", lambda *a: calls.append(a) or {"result": result})
    assert agent_schedules.run_due() == 1
    item = next(i for i in client.get("/agent-schedules").json() if i["id"] == sid)
    assert item["status"] == "paused" and item["last_status"] == expected
    assert agent_schedules.run_due(utc_now() + agent_schedules.timedelta(days=1)) == 0
    assert len(calls) == 1


@pytest.mark.parametrize("raise_error", [True, False])
def test_late_completion_cannot_override_recovery(client, monkeypatch, raise_error):
    sid = schedule()
    def interrupted(*args):
        assert agent_schedules.run_due(utc_now() + agent_schedules.timedelta(days=1)) == 0
        with SessionLocal() as db:
            agent_schedules.reconcile(db)
        if raise_error:
            raise OSError("synthetic secret path")
        return {"result": {"status": "ok", "integrity_verified": True, "size_bytes": 100}}
    monkeypatch.setattr(tools, "run", interrupted)
    agent_schedules.run_due()
    item = next(i for i in client.get("/agent-schedules").json() if i["id"] == sid)
    assert item["status"] == "paused" and item["last_status"] == "uncertain"
    assert "synthetic secret" not in str(item)


def test_reconcile_preserves_cancelled_state(client):
    sid = schedule("time.status", "cancelled", "running")
    with SessionLocal() as db:
        agent_schedules.reconcile(db)
        assert db.get(models.AgentSchedule, sid).status == "cancelled"
    assert client.post(f"/agent-schedules/{sid}/resume").status_code == 409


def test_resume_cannot_bypass_active_limit(client, monkeypatch):
    sid = schedule("time.status", "paused")
    schedule("time.status")
    monkeypatch.setattr(agent_schedules, "MAX_ACTIVE", 1)
    assert client.post(f"/agent-schedules/{sid}/resume").status_code == 409


@pytest.mark.parametrize("result,expected", [({"status": "failed"}, "failed"), ({"status": "skipped"}, "skipped"), ({"status": "ok"}, "uncertain")])
def test_task_does_not_confuse_handler_return_with_success(client, monkeypatch, result, expected):
    with SessionLocal() as db:
        tid = agent_tasks.propose(db, None, "backup.create", "synthetic test").id
    monkeypatch.setattr(tools, "run", lambda *a: {"result": {**result, "path": "secret-path", "reason": "secret-reason"}})
    body = client.post(f"/agent-tasks/{tid}/approve").json()
    assert body["status"] == expected
    assert "secret" not in str(body)
    assert client.post(f"/agent-tasks/{tid}/approve").status_code == 409


def test_task_exception_is_uncertain_and_cannot_repeat(client, monkeypatch):
    with SessionLocal() as db:
        tid = agent_tasks.propose(db, None, "backup.create", "synthetic test").id
    def interrupted(*args):
        raise OSError("secret path")
    monkeypatch.setattr(tools, "run", interrupted)
    body = client.post(f"/agent-tasks/{tid}/approve").json()
    assert body["status"] == "uncertain" and "secret" not in str(body)
    assert client.post(f"/agent-tasks/{tid}/approve").status_code == 409


def test_real_sqlite_backup_has_checked_integrity_and_unique_names(client, monkeypatch, tmp_path):
    monkeypatch.setenv("AGENT_ZERO_DATA_DIR", str(tmp_path))
    first, second = backup.create_backup(), backup.create_backup()
    assert first["backup_id"] != second["backup_id"]
    status, evidence = action_results.assess("backup.create", {"result": second})
    assert status == "done" and evidence["verified"] is True
    assert "path" not in evidence["result"]


def test_global_call_budget_stops_invalid_tool_loop(monkeypatch):
    monkeypatch.setattr(agent_loop, "MAX_MODEL_CALLS", 2)
    calls = []
    monkeypatch.setattr(local_model, "chat", lambda *a, **k: calls.append(a) or ('{"tool":"unknown"}', "synthetic"))
    answer, _, steps, proposals = agent_loop.run([{"role": "user", "content": "synthetic"}])
    assert len(calls) == agent_loop.MAX_MODEL_CALLS
    assert "limite de chamadas" in answer and steps == [] and proposals == []


def test_oversized_context_does_not_call_model(monkeypatch):
    def forbidden(*a, **k):
        raise AssertionError("model must not be called")
    monkeypatch.setattr(local_model, "chat", forbidden)
    answer, *_ = agent_loop.run([{"role": "user", "content": "x" * agent_loop.MAX_CONTEXT_CHARS}])
    assert "contexto excede" in answer


def test_oversized_tool_result_stops_before_more_model_calls(monkeypatch):
    calls = []
    monkeypatch.setattr(local_model, "chat", lambda *a, **k: calls.append(a) or ('{"tool":"time.status"}', "synthetic"))
    monkeypatch.setattr(tools, "run", lambda *a: {"result": {"data": "x" * agent_loop.MAX_TOOL_RESULT_CHARS}, "observed_at": "now"})
    answer, _, steps, _ = agent_loop.run([{"role": "user", "content": "synthetic"}])
    assert len(calls) == 1 and len(steps) == 1
    assert "demasiado extenso" in answer


def test_late_model_response_never_starts_a_tool(monkeypatch):
    ticks = iter([0, 0, agent_loop.MAX_ELAPSED_SECONDS + 1])
    monkeypatch.setattr(agent_loop, "monotonic", lambda: next(ticks))
    monkeypatch.setattr(local_model, "chat", lambda *a, **k: ('{"tool":"time.status"}', "synthetic"))
    def forbidden(*a, **k):
        raise AssertionError("tool must not run after deadline")
    monkeypatch.setattr(tools, "run", forbidden)
    answer, *_ = agent_loop.run([{"role": "user", "content": "synthetic"}])
    assert "depois do orçamento" in answer


def test_expired_generation_budget_is_reset_after_scope(monkeypatch):
    monkeypatch.setattr(local_model, "monotonic", lambda: 2)
    with local_model.generation_budget(1):
        with pytest.raises(local_model.GenerationBudgetExceeded):
            local_model._post_chat([], "synthetic", True)
    assert local_model._generation_deadline.get() is None


def test_request_timeout_is_bounded_by_remaining_budget(monkeypatch):
    captured = {}
    class Session:
        def __enter__(self):
            return self
        def __exit__(self, *args):
            pass
        def post(self, *args, **kwargs):
            captured.update(kwargs)
            assert self.trust_env is False
            return "synthetic response"
    monkeypatch.setattr(local_model.requests, "Session", Session)
    monkeypatch.setattr(local_model, "monotonic", lambda: 100)
    with local_model.generation_budget(105):
        assert local_model._post_chat([], "synthetic", True) == "synthetic response"
    assert captured["timeout"] == (3, 5)
    assert captured["allow_redirects"] is False
