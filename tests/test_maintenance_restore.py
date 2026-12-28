import sqlite3
from contextlib import closing
import pytest
from sqlalchemy import create_engine
from core.ops import maintenance_restore as restore, backup
from core import migrations


@pytest.fixture
def environment(tmp_path, monkeypatch):
    live = tmp_path / "live.db"
    folder = tmp_path / "backups"
    folder.mkdir()
    saved = folder / "agent-zero-synthetic.db"
    engine = create_engine("sqlite:///" + live.as_posix())
    migrations.initialize_schema(engine)
    engine.dispose()
    with closing(sqlite3.connect(live)) as db:
        with db:
            db.execute("INSERT INTO notes(title,content) VALUES('Synthetic','before')")
    saved.write_bytes(live.read_bytes())
    with closing(sqlite3.connect(live)) as db:
        with db:
            db.execute("UPDATE notes SET content='after'")
    monkeypatch.setattr(restore, "data_directory", lambda: tmp_path / "private-data")
    monkeypatch.setattr(backup, "database_path", lambda: live)
    monkeypatch.setattr(backup, "backup_directory", lambda: folder)
    monkeypatch.setattr(restore, "_offline", lambda: None)
    return live, saved


def test_restore_requires_approval_preserves_before_and_runs_once(environment):
    live, saved = environment
    plan = restore.prepare(saved.name)
    assert plan["status"] == "proposed"
    restore.apply_pending()
    with closing(sqlite3.connect(live)) as db:
        assert db.execute("SELECT content FROM notes").fetchone()[0] == "after"
    restore.approve(plan["id"])
    applied = restore.apply_pending()
    assert applied["status"] == "applied" and applied["integrity_verified"]
    with closing(sqlite3.connect(live)) as db:
        assert db.execute("SELECT content FROM notes").fetchone()[0] == "before"
    with closing(sqlite3.connect(restore._folder() / applied["safety_backup_id"])) as db:
        assert db.execute("SELECT content FROM notes").fetchone()[0] == "after"
    before = live.read_bytes()
    assert restore.apply_pending()["status"] == "applied"
    assert live.read_bytes() == before


def test_db_change_cancels_restore_without_losing_data(environment):
    live, saved = environment
    plan = restore.prepare(saved.name)
    restore.approve(plan["id"])
    with closing(sqlite3.connect(live)) as db:
        with db:
            db.execute("UPDATE notes SET content='new-manual-change'")
    assert restore.apply_pending()["status"] == "cancelled"
    with closing(sqlite3.connect(live)) as db:
        assert db.execute("SELECT content FROM notes").fetchone()[0] == "new-manual-change"


def test_online_or_pending_journal_restore_refused(environment, monkeypatch):
    live, saved = environment
    plan = restore.prepare(saved.name)
    restore.approve(plan["id"])
    def online():
        raise restore.RestoreUnavailable("Serviço ainda está ativo.")
    monkeypatch.setattr(restore, "_offline", online)
    with pytest.raises(restore.RestoreUnavailable):
        restore.apply_pending()
    assert restore.status()["status"] == "approved"
    restore.cancel()
    live.with_name(live.name + "-wal").write_bytes(b"pending")
    with pytest.raises(restore.RestoreUnavailable):
        restore.prepare(saved.name)


def test_restore_refused_while_any_service_holds_db_lock(environment):
    from core.ops import maintenance_lock
    live, saved = environment
    plan = restore.prepare(saved.name)
    restore.approve(plan["id"])
    with maintenance_lock.hold_service_lock():
        with pytest.raises(restore.RestoreUnavailable):
            restore.apply_pending()
    assert restore.status()["status"] == "approved"
    assert live.read_bytes()  # banco ativo intacto
    assert restore.apply_pending()["status"] == "applied"
