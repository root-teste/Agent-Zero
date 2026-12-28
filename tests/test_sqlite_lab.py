import base64
import sqlite3
from core.ops import sqlite_lab
from core import database, models


def sample(tmp_path, extra=""):
    source = tmp_path / "synthetic.db"
    with sqlite3.connect(source) as db:
        db.executescript("CREATE TABLE parent(id INTEGER PRIMARY KEY); CREATE TABLE child(id INTEGER PRIMARY KEY,parent_id INTEGER REFERENCES parent(id)); INSERT INTO parent VALUES(1); INSERT INTO child VALUES(1,1),(2,99);" + extra)
    return source


def upload(client, path):
    response = client.post("/integrations/sqlite/copies", json={"content_base64": base64.b64encode(path.read_bytes()).decode(), "consent": True})
    assert response.status_code == 200, response.text
    return response.json()["workspace_id"]


def test_orphans_repaired_only_in_copy_after_approval(client, tmp_path):
    source = sample(tmp_path)
    original = source.read_bytes()
    workspace = upload(client, source)
    report = client.get("/integrations/sqlite/copies/" + workspace).json()
    assert report["orphan_count"] == 1 and report["repairable"]
    proposal = client.post("/integrations/sqlite/repair-proposals", json={"workspace_id": workspace, "expected_sha256": report["sha256"]}).json()
    assert source.read_bytes() == original
    result = client.post(f"/integrations/proposals/{proposal['id']}/approve", json={"digest": proposal["digest"], "consent": True}).json()
    assert result["status"] == "applied" and result["result"]["rows_removed"] == 1
    assert not result["result"]["production_modified"]
    assert client.get("/integrations/sqlite/copies/" + workspace).json()["orphan_count"] == 0
    folder = sqlite_lab.workspace(workspace)
    with sqlite3.connect(folder / result["result"]["backup_id"]) as db:
        assert db.execute("SELECT count(*) FROM child").fetchone()[0] == 2
    with sqlite3.connect(folder / "working.db") as db:
        assert db.execute("SELECT id FROM child").fetchall() == [(1,)]
    assert source.read_bytes() == original


def test_triggers_or_incoming_references_block_repair(client, tmp_path):
    source = sample(tmp_path, "CREATE TABLE grandchild(id INTEGER REFERENCES child(id));")
    workspace = upload(client, source)
    report = client.get("/integrations/sqlite/copies/" + workspace).json()
    assert not report["repairable"]
    assert client.post("/integrations/sqlite/repair-proposals", json={"workspace_id": workspace, "expected_sha256": report["sha256"]}).status_code == 409


def test_shadowed_rowid_blocks_repair(client, tmp_path):
    source = sample(tmp_path, "ALTER TABLE child ADD COLUMN rowid INTEGER;")
    report = client.get("/integrations/sqlite/copies/" + upload(client, source)).json()
    assert not report["repairable"]


def test_changed_working_copy_rejects_repair(client, tmp_path):
    workspace = upload(client, sample(tmp_path))
    report = client.get("/integrations/sqlite/copies/" + workspace).json()
    with sqlite3.connect(sqlite_lab.workspace(workspace) / "working.db") as db:
        db.execute("INSERT INTO parent VALUES(2)")
    result = client.post("/integrations/sqlite/repair-proposals", json={"workspace_id": workspace, "expected_sha256": report["sha256"]})
    assert result.status_code == 409


def test_backup_restore_catalogue_only_and_integrity(client):
    from core.ops import backup
    created = backup.create_backup()
    assert created["status"] == "ok"
    result = client.post("/integrations/sqlite/restore-copy", json={"backup_id": created["backup_id"], "consent": True})
    assert result.status_code == 200, result.text
    assert result.json()["isolated_copy"] and not result.json()["production_modified"]
    rejected = client.post("/integrations/sqlite/restore-copy", json={"backup_id": "../../private.db", "consent": True})
    assert rejected.status_code == 409


def test_malformed_copy_and_paths_rejected(client):
    assert client.post("/integrations/sqlite/copies", json={"content_base64": "a" * 30, "consent": True}).status_code == 422
    assert client.get("/integrations/sqlite/copies/invalid-id").status_code == 409


def test_postgres_readiness_is_honest(client):
    report = client.get("/integrations/postgres/recovery-readiness").json()
    assert report["status"] == "not_ready" and not report["executed"]
