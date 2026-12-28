"""Limites e isolamento da delegação Paperclip -> agente local."""
import json

import pytest
from sqlalchemy import text

from core import database, migrations, models
from core.session import delegate
from core.llm import local_model
from core.integrations import paperclip_client


@pytest.fixture
def db():
    models.Base.metadata.drop_all(database.engine)
    with database.engine.begin() as connection:
        connection.execute(text("DROP TABLE IF EXISTS knowledge_fts"))
    migrations.initialize_schema(database.engine)
    with database.SessionLocal() as session:
        yield session


def test_delegate_scope_excludes_core_and_diagnostics():
    names = set(delegate._tools())
    assert not any(name.startswith(("core.", "system.")) for name in names)
    assert {"node.exec", "node.list", "memory.recall"} <= names


def test_publish_failure_does_not_leak_the_internal_error(db, monkeypatch):
    monkeypatch.setattr(local_model, "chat", lambda *args, **kwargs: (json.dumps({"answer": "ok"}), "fake"))

    def unavailable(issue, body):
        raise paperclip_client.PaperclipUnavailable(r"C:\segredo\token-interno")

    monkeypatch.setattr(paperclip_client, "comment", unavailable)
    result = delegate.run("analise", issue="PES-1", private=True)
    assert result["ok"] is False
    assert result["publish_error"] == "Não foi possível publicar o resultado na tarefa."
    assert "segredo" not in json.dumps(result) and "token-interno" not in json.dumps(result)


def test_submit_refuses_to_grow_without_bound(monkeypatch):
    monkeypatch.setattr(delegate, "MAX_JOBS", 2)
    monkeypatch.setattr(delegate, "run", lambda *args, **kwargs: {"ok": True, "answer": "x"})
    delegate._jobs.clear()
    try:
        job_ids = [delegate.submit("tarefa") for _ in range(3)]
        results = [delegate.wait(job_id) for job_id in job_ids]
        assert results[0]["ok"] is True and results[1]["ok"] is True
        assert results[2]["busy"] is True
    finally:
        delegate._jobs.clear()
