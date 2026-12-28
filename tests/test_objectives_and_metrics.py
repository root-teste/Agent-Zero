import contextvars
import json
import pytest
from core.session import objectives
from core.llm import inference_metrics, local_model
from core import models
from core.config import settings
from core.database import SessionLocal
from tests.test_agent_loop import scripted


def conversation(client, profile="general"):
    return client.post("/chat/conversations", json={"title": "synthetic", "profile": profile}).json()["id"]


def turn(client, cid, content="check", objective_id=None):
    return client.post(f"/chat/conversations/{cid}/messages", json={"content": content,
        "use_tools": True, "objective_id": objective_id})


def test_tool_turn_has_plan_checkpoints_and_no_automatic_completion(client, monkeypatch):
    cid = conversation(client)
    scripted(monkeypatch, ['{"tool":"time.status"}', '{"answer":"Evidence collected"}'])
    response = turn(client, cid)
    assert response.status_code == 200
    item = client.get(f"/objectives/{response.json()['objective_id']}").json()
    assert item["status"] == "answered" and len(item["plan"]) == 3
    assert item["events"][0]["tool_id"] == "time.status"
    assert "result" not in item["events"][0]
    assert item["usage"]["prompt_tokens"] is None
    assert item["classification"] == "private" and item["external_delegation"] is False


def test_resume_does_not_recreate_proposals_even_after_approval(client, monkeypatch):
    from core.toolbox import tools
    cid = conversation(client)
    scripted(monkeypatch, ['{"propose":{"tool":"backup.create","reason":"copy"}}', '{"answer":"Awaiting approval"}'])
    first = turn(client, cid).json()
    oid = first["objective_id"]
    item = client.get(f"/objectives/{oid}").json()
    assert item["status"] == "awaiting_approval"
    tid = item["events"][0]["task_id"]
    confirmed = {"verified": True, "note": "Verified the requested criterion"}
    assert client.post(f"/objectives/{oid}/complete", json=confirmed).status_code == 409
    monkeypatch.setattr(tools, "run", lambda *a: {"result": {"status":"ok", "integrity_verified":True, "size_bytes":123}})
    assert client.post(f"/agent-tasks/{tid}/approve").json()["status"] == "done"
    scripted(monkeypatch, ['{"propose":{"tool":"backup.create","reason":"different wording"}}'])
    resumed = turn(client, cid, "continue", oid)
    assert resumed.status_code == 200 and resumed.json()["objective_id"] == oid
    assert len(client.get("/agent-tasks").json()) == 1
    assert client.get(f"/objectives/{oid}").json()["status"] == "needs_review"
    assert client.post(f"/objectives/{oid}/complete", json=confirmed).json()["status"] == "completed"
    assert turn(client, cid, "again", oid).status_code == 409


def test_missing_model_preserves_objective_for_review(client, monkeypatch):
    cid = conversation(client)
    def broken(*a, **k):
        raise local_model.ModelUnavailable("private path")
    monkeypatch.setattr(local_model, "chat", broken)
    response = turn(client, cid)
    assert response.status_code == 503 and "private path" not in response.text
    item = client.get("/objectives").json()[0]
    assert item["status"] == "waiting_local_model"
    assert response.json()["detail"]["objective_id"] == item["id"]
    from core.routers.chat import generation_lock
    assert not generation_lock.locked()


def test_resume_checkpoint_data_is_marked_historical(client, monkeypatch):
    cid = conversation(client)
    scripted(monkeypatch, ['{"tool":"time.status"}', '{"answer":"first"}'])
    oid = turn(client, cid).json()["objective_id"]
    calls = scripted(monkeypatch, ['{"answer":"continued"}'])
    assert turn(client, cid, "continue", oid).status_code == 200
    assert "Leituras antigas não comprovam" in calls[0]["messages"][-1]["content"]
    assert "time.status" in calls[0]["messages"][-1]["content"]
    assert '"goal": "check"' in calls[0]["messages"][-1]["content"]


def test_conversation_boundary_lab_and_strict_decisions(client, monkeypatch):
    cid = conversation(client)
    created = client.post("/objectives", json={"conversation_id":cid,"goal":"synthetic","criterion":"Verified evidence"})
    oid = created.json()["id"]
    assert turn(client, conversation(client), objective_id=oid).status_code == 404
    assert client.post("/objectives", json={"conversation_id":conversation(client,"lab"),"goal":"x","criterion":"valid criterion"}).status_code == 409
    assert client.post(f"/chat/conversations/{cid}/messages",json={"content":"x","objective_id":oid}).status_code == 422
    for acknowledgment in (False, 1, "true"):
        assert client.post(f"/objectives/{oid}/complete",json={"verified":acknowledgment,"note":"Verified evidence"}).status_code == 422
    assert client.post(f"/objectives/{oid}/complete",json={"verified":True,"note":"     "}).status_code == 422
    client.headers.pop("x-api-key")
    assert client.get("/objectives").status_code == 401
    assert client.get("/inference-metrics").status_code == 401


def test_restart_does_not_execute_and_cancelling_goal_keeps_proposals(client, monkeypatch):
    cid = conversation(client)
    with SessionLocal() as db:
        item = objectives.begin(db, cid, "synthetic")
        oid = item.id
        assert objectives.reconcile(db) == 1
        db.refresh(item)
        assert item.status == "interrupted"
    scripted(monkeypatch, ['{"propose":{"tool":"backup.create"}}','{"answer":"proposed"}'])
    assert turn(client, cid, "continue", oid).status_code == 200
    assert client.post(f"/objectives/{oid}/cancel",json={"verified":True,"note":"Cancel this objective"}).json()["status"] == "cancelled"
    assert client.get("/agent-tasks").json()[0]["status"] == "proposed"


def test_checkpoint_reservation_prevents_orphan_proposal_on_limit(client):
    cid = conversation(client)
    with SessionLocal() as db:
        item = objectives.create(db, cid, "synthetic")
        item.events = [{"kind":"read"}] * (objectives.MAX_EVENTS - 4)
        db.commit()
        with pytest.raises(objectives.ObjectiveConflict):
            objectives.begin(db, cid, "continue", item.id)
        db.refresh(item)
        assert item.status == "ready"


def transport(monkeypatch, streaming=False, length=False):
    monkeypatch.setattr(settings, "LOCAL_MODEL_ENABLED", True)
    monkeypatch.setattr(settings, "OLLAMA_URL", "http://127.0.0.1:11434")
    payload = {"message":{"content":"PRIVATE_OUTPUT_MARKER"},"model":"untrusted-name",
               "done":True,"done_reason":"length" if length else "stop", "prompt_eval_count":30,
               "eval_count":12,"prompt_eval_duration":120000,"eval_duration":90000}
    class Response:
        status_code = 200
        def json(self): return payload
        def iter_lines(self):
            yield json.dumps({"message":{"content":"PRIVATE_OUTPUT_MARKER"}}).encode()
            yield json.dumps(payload).encode()
        def close(self): pass
    class Session:
        def __enter__(self): return self
        def __exit__(self,*a): pass
        def post(self,*a,**k): return Response()
    monkeypatch.setattr(local_model.requests,"Session",Session)


def test_metrics_are_persisted_correlated_and_contain_no_content(client, monkeypatch):
    cid = conversation(client)
    oid = client.post("/objectives",json={"conversation_id":cid,"goal":"private goal","criterion":"Verify evidence"}).json()["id"]
    transport(monkeypatch)
    with inference_metrics.scope(oid,cid):
        local_model.chat([{"role":"user","content":"PRIVATE_PROMPT_MARKER"}])
    with SessionLocal() as db:
        row = db.query(models.InferenceMeasurement).one()
        assert row.objective_id == oid and row.conversation_id == cid
        assert row.model == settings.OLLAMA_MODEL and row.transport_attempts == 1
        assert row.prompt_tokens == 30 and row.output_tokens == 12 and row.outcome == "done"
        assert "PRIVATE" not in str({c.name:getattr(row,c.name) for c in row.__table__.columns})
    body = client.get(f"/objectives/{oid}").json()["usage"]
    assert body["prompt_tokens"] == 30 and body["prompt_tokens_samples"] == 1
    assert body["cache_hit_rate"] is None and body["gpu_energy_measured"] is False
    assert client.delete(f"/chat/conversations/{cid}").status_code == 200
    with SessionLocal() as db:
        assert db.query(models.Objective).count() == db.query(models.InferenceMeasurement).count() == 0


def test_stream_metrics_survive_context_switch_between_chunks(client, monkeypatch):
    transport(monkeypatch)
    generator = local_model.iter_chat([{"role":"user","content":"private"}])
    assert contextvars.Context().run(next,generator)[0] == "chunk"
    assert contextvars.Context().run(next,generator)[0] == "done"
    with pytest.raises(StopIteration): contextvars.Context().run(next,generator)
    with SessionLocal() as db:
        row = db.query(models.InferenceMeasurement).one()
        assert row.streamed and row.output_tokens == 12 and row.outcome == "done"


def test_length_is_counted_without_being_marked_success(client, monkeypatch):
    transport(monkeypatch,length=True)
    with pytest.raises(local_model.ModelUnavailable):
        local_model.chat([{"role":"user","content":"private"}])
    assert client.get("/inference-metrics").json()["failures"] == 1
    with SessionLocal() as db:
        assert db.query(models.InferenceMeasurement).one().outcome == "length"


def test_metrics_failure_does_not_repeat_model_or_fabricate_zero_tokens(client, monkeypatch):
    @inference_metrics.measured
    def fake(messages, model=None): return "answer"
    def broken(): raise OSError("private database error")
    before = inference_metrics._persistence_failures
    monkeypatch.setattr(inference_metrics,"SessionLocal",broken)
    assert fake([]) == "answer"
    assert inference_metrics._persistence_failures == before + 1
    body = client.get("/inference-metrics").json()
    assert body["prompt_tokens"] is None and body["persistence_failures_since_start"] >= 1


def test_upgrade_from_six_preserves_conversation_and_adds_measurements(tmp_path):
    from sqlalchemy import create_engine, inspect
    from core import migrations
    engine = create_engine(f"sqlite:///{(tmp_path / 'old.db').as_posix()}")
    try:
        tables = [table for table in models.Base.metadata.sorted_tables
                  if table.name not in ("objectives", "inference_measurements")]
        models.Base.metadata.create_all(engine, tables=tables)
        with engine.begin() as db:
            for revision in range(1,7):
                db.execute(models.SchemaRevision.__table__.insert().values(version=revision))
            db.execute(models.Conversation.__table__.insert().values(id=8,title="preserve"))
        migrations.initialize_schema(engine)
        migrations.initialize_schema(engine)
        with engine.connect() as db:
            assert db.execute(models.Conversation.__table__.select()).one().title == "preserve"
        assert {"objectives","inference_measurements"}.issubset(inspect(engine).get_table_names())
    finally:
        engine.dispose()
