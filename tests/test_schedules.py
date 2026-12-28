"""Agendamentos do agente: aprovação, execução uma vez por ocorrência, pausa, falhas e reinício."""
import pytest

from core.session import agent_schedules
from core.llm import local_model
from core import models
from core.toolbox import tools
from core.clock import utc_now
from core.database import SessionLocal


@pytest.fixture(autouse=True)
def clean_schedules():
    from core import database, migrations
    migrations.initialize_schema(database.engine)
    db = SessionLocal()
    try:
        db.query(models.AgentScheduleReview).delete()
        db.query(models.AgentSchedule).delete()
        db.commit()
    finally:
        db.close()
    yield


@pytest.fixture
def ran(monkeypatch):
    executed = []

    def fake_run(tool_id, args):
        executed.append(tool_id)
        return {"tool_id": tool_id, "result": {"ok": True}, "observed_at": "2026-11-01T00:00:00+00:00"}

    monkeypatch.setattr(tools, "run", fake_run)
    return executed


def make_proposal(client, cid, tool_id="time.status", minutes=60):
    db = SessionLocal()
    try:
        return agent_schedules.propose(db, cid, tool_id, "verificar periodicamente", minutes).id
    finally:
        db.close()


def test_agent_proposes_schedule_and_approval_activates_it(client, monkeypatch):
    replies = ['{"propose": {"tool": "time.status", "reason": "acompanhar a hora", "every_minutes": 60}}',
               '{"answer": "Propus um agendamento; aguarda a sua aprovação."}']
    monkeypatch.setattr(local_model, "chat", lambda messages, model=None, json_mode=False: (replies.pop(0), "m"))
    cid = client.post("/chat/conversations", json={"title": "agenda"}).json()["id"]
    body = client.post(f"/chat/conversations/{cid}/messages", json={"content": "avisa-me de hora em hora", "use_tools": True}).json()
    proposal = next(s for s in body["sources"] if s["source_type"] == "schedule_proposal")
    schedule_id = proposal["schedule_id"]
    assert client.get("/agent-schedules", params={"status": "proposed"}).json()[0]["id"] == schedule_id
    active = client.post(f"/agent-schedules/{schedule_id}/approve").json()
    assert active["status"] == "active"
    assert active["next_run_at"] is not None
    assert client.post(f"/agent-schedules/{schedule_id}/approve").status_code == 409


def test_intervals_outside_limits_are_refused():
    db = SessionLocal()
    try:
        with pytest.raises(ValueError):
            agent_schedules.propose(db, None, "time.status", "x", 5)
        with pytest.raises(ValueError):
            agent_schedules.propose(db, None, "time.status", "x", 10 ** 6)
        with pytest.raises(ValueError):
            agent_schedules.propose(db, None, "shell.exec", "x", 60)
    finally:
        db.close()


def test_due_occurrence_runs_exactly_once(ran):
    db = SessionLocal()
    try:
        item = agent_schedules.propose(db, None, "time.status", "x", 15)
        agent_schedules.approve(db, item.id)
        db.refresh(item)
        when = item.next_run_at
    finally:
        db.close()
    later = when + agent_schedules.timedelta(seconds=1)
    assert agent_schedules.run_due(later) == 1
    assert agent_schedules.run_due(later) == 0
    assert ran == ["time.status"]


def test_paused_schedule_does_not_run_and_resume_restarts_calendar(ran):
    db = SessionLocal()
    try:
        item = agent_schedules.propose(db, None, "time.status", "x", 15)
        agent_schedules.approve(db, item.id)
        agent_schedules.pause(db, item.id)
        db.expire_all()
        paused_status = db.get(models.AgentSchedule, item.id).status
        due = utc_now() + agent_schedules.timedelta(days=1)
        assert agent_schedules.run_due(due) == 0
        resumed = agent_schedules.resume(db, item.id)
        assert resumed.status == "active"
    finally:
        db.close()
    assert ran == []
    assert paused_status == "paused"


def test_write_action_never_runs_before_approval(ran):
    db = SessionLocal()
    try:
        item = agent_schedules.propose(db, None, "backup.create", "cópia periódica", 60)
        db.refresh(item)
        assert item.status == "proposed"
        assert agent_schedules.run_due(utc_now() + agent_schedules.timedelta(days=30)) == 0
        agent_schedules.reject(db, item.id)
        with pytest.raises(agent_schedules.ScheduleConflict):
            agent_schedules.approve(db, item.id)
    finally:
        db.close()
    assert ran == []


def test_failed_execution_is_recorded_without_retry(monkeypatch):
    def broken(tool_id, args):
        raise OSError("falha interna")
    monkeypatch.setattr(tools, "run", broken)
    db = SessionLocal()
    try:
        item = agent_schedules.propose(db, None, "time.status", "x", 15)
        agent_schedules.approve(db, item.id)
        db.refresh(item)
        when = item.next_run_at
    finally:
        db.close()
    assert agent_schedules.run_due(when + agent_schedules.timedelta(seconds=1)) == 1
    db = SessionLocal()
    try:
        item = db.get(models.AgentSchedule, item.id)
        assert item.last_status == "failed"
        assert "falha interna" not in str(item.last_result)
    finally:
        db.close()


def test_restart_marks_running_occurrence_uncertain_not_repeated(ran):
    db = SessionLocal()
    try:
        item = agent_schedules.propose(db, None, "time.status", "x", 15)
        agent_schedules.approve(db, item.id)
        db.execute(models.AgentSchedule.__table__.update().where(
            models.AgentSchedule.id == item.id).values(last_status="running"))
        db.commit()
        assert agent_schedules.reconcile(db) >= 1
        db.refresh(item)
        assert item.last_status == "uncertain"
        assert item.status == "paused"
    finally:
        db.close()
    assert ran == []


def test_active_schedules_are_capped(monkeypatch):
    monkeypatch.setattr(agent_schedules, "MAX_ACTIVE", 1)
    db = SessionLocal()
    try:
        first = agent_schedules.propose(db, None, "time.status", "a", 60)
        second = agent_schedules.propose(db, None, "time.status", "b", 60)
        agent_schedules.approve(db, first.id)
        with pytest.raises(agent_schedules.ScheduleConflict):
            agent_schedules.approve(db, second.id)
    finally:
        db.close()


def test_cancelled_schedule_cannot_be_resumed(client, ran):
    schedule_id = make_proposal(client, None)
    client.post(f"/agent-schedules/{schedule_id}/approve")
    assert client.post(f"/agent-schedules/{schedule_id}/cancel").json()["status"] == "cancelled"
    assert client.post(f"/agent-schedules/{schedule_id}/resume").status_code == 409
