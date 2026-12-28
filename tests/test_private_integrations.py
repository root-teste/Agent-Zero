import json
import uuid
from pathlib import Path
import pytest
from core import database, models
from core.guard import private_connections
from core.integrations import immich, calendar_bridge
from core.brain import canonical_notes
from core.config import settings

ALBUM = str(uuid.UUID(int=1))
ASSET = str(uuid.UUID(int=2))
CONFIG = {"url": "http://10.20.0.2:2283", "allow_http": True, "key": "synthetic-only", "connection_id": str(uuid.UUID(int=3))}


@pytest.fixture
def connected(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "SECOND_BRAIN_ROOT", str(tmp_path))
    monkeypatch.setattr(private_connections, "load", lambda name: dict(CONFIG))
    state = {"items": [{"id": ASSET, "originalFileName": "convite.jpg", "updatedAt": "v1",
                        "exifInfo": {"dateTimeOriginal": "2026-01-01T12:00:00Z", "latitude": 99},
                        "originalPath": "/private/path", "people": [{"name": "never-copy"}]}], "total": 1}
    def request(config, method, path, body=None):
        if path == "/api/albums":
            return [{"id": ALBUM, "albumName": "Synthetic", "assetCount": 1}]
        items = state["items"]
        if body.get("id"):
            items = [i for i in items if i["id"] == body["id"]]
            total = len(items)
        else:
            total = state["total"]
        return {"assets": {"items": items, "total": total, "nextPage": state.get("next")}}
    monkeypatch.setattr(immich, "_request", request)
    return state


def start_scope(client):
    result = client.post("/integrations/immich/scopes", json={"album_id": ALBUM, "consent": True})
    assert result.status_code == 200, result.text
    scope = result.json()["id"]
    response = client.post(f"/integrations/immich/scopes/{scope}/sync")
    assert response.status_code == 200, response.text
    return scope, response.json()


def test_album_scope_dedup_minimal_data_and_removal(client, connected):
    scope, first = start_scope(client)
    assert first["added"] == 1
    assert "latitude" not in json.dumps(first) and "never-copy" not in json.dumps(first)
    assert "originalPath" not in json.dumps(first)
    again = client.post(f"/integrations/immich/scopes/{scope}/sync").json()
    assert again["added"] == again["changed"] == 0
    connected["items"] = []
    connected["total"] = 0
    removed = client.post(f"/integrations/immich/scopes/{scope}/sync").json()
    assert removed["removed_from_scope"] == 1 and removed["notes_deleted"] == 0
    assert not removed["items"][0]["active"]


def test_partial_page_and_failures_never_mean_deletion(client, connected, monkeypatch):
    scope, first = start_scope(client)
    original = immich._request
    def partial(config, method, path, body=None):
        if body and not body.get("id"):
            return {"assets": {"items": [], "total": 200, "nextPage": "2"}}
        return original(config, method, path, body)
    monkeypatch.setattr(immich, "_request", partial)
    result = client.post(f"/integrations/immich/scopes/{scope}/sync").json()
    assert result["removed_from_scope"] == 0 and result["items"][0]["active"]
    monkeypatch.setattr(immich, "_request", lambda *a, **kw: (_ for _ in ()).throw(immich.ImmichUnavailable("Indisponível.")))
    assert client.post(f"/integrations/immich/scopes/{scope}/sync").status_code == 409
    with database.SessionLocal() as db:
        assert db.get(models.SourceEvidence, first["items"][0]["id"]).active


def test_note_preview_backup_index_and_idempotent_approval(client, connected, tmp_path):
    note = tmp_path / "memoria.md"
    note.write_text("# Manual\nTexto anterior.\n", encoding="utf-8")
    before = client.post("/integrations/notes/snapshot", json={"path": "memoria.md"}).json()
    proposal = client.post("/integrations/notes/proposals", json={"path": "memoria.md", "content": "# Manual\nTexto novo.\n", "expected_sha256": before["sha256"]}).json()
    assert "+Texto novo." in proposal["diff"]
    result = client.post(f"/integrations/proposals/{proposal['id']}/approve", json={"digest": proposal["digest"], "consent": True})
    assert result.status_code == 200, result.text
    assert result.json()["status"] == "applied"
    backup_id = result.json()["result"]["backup_id"]
    from core.runtime_paths import data_directory
    assert (data_directory() / "note-backups" / backup_id).read_bytes().decode("utf-8") == before["content"]
    assert note.read_text(encoding="utf-8") == "# Manual\nTexto novo.\n"
    repeat = client.post(f"/integrations/proposals/{proposal['id']}/approve", json={"digest": proposal["digest"], "consent": True}).json()
    assert repeat["result"]["backup_id"] == backup_id
    from core.brain.memory import search
    assert search(str(tmp_path), "Manual", 3)[0]["content_sha256"] == result.json()["result"]["sha256"]


def test_manual_edits_block_write_and_changed_source_blocks_approval(client, connected, tmp_path):
    scope, first = start_scope(client)
    item = first["items"][0]
    refs = [{"id": item["id"], "digest": item["digest"]}]
    proposal = client.post("/integrations/notes/proposals", json={"path": "origem.md", "content": "# Origem", "evidence": refs}).json()
    connected["items"][0]["updatedAt"] = "v2"
    blocked = client.post(f"/integrations/proposals/{proposal['id']}/approve", json={"digest": proposal["digest"], "consent": True})
    assert blocked.status_code == 409 and not (tmp_path / "origem.md").exists()
    assert client.get("/integrations/proposals").json()[0]["review_required"]
    other = client.post("/integrations/notes/proposals", json={"path": "manual.md", "content": "agent"}).json()
    (tmp_path / "manual.md").write_text("human", encoding="utf-8")
    result = client.post(f"/integrations/proposals/{other['id']}/approve", json={"digest": other["digest"], "consent": True}).json()
    assert result["status"] == "conflict"
    assert (tmp_path / "manual.md").read_text() == "human"


@pytest.mark.parametrize("path", ["../outside.md", "C:/outside.md", "90-Config/test.md", ".git/test.md", "password.md", "folder\\test.md"])
def test_note_path_containment(client, connected, path):
    assert client.post("/integrations/notes/proposals", json={"path": path, "content": "x"}).status_code == 409


def test_switching_connection_revokes_old_album(client, connected, monkeypatch):
    scope, first = start_scope(client)
    monkeypatch.setattr(private_connections, "load", lambda name: dict(CONFIG, connection_id=str(uuid.UUID(int=9))))
    assert client.get(f"/integrations/immich/scopes/{scope}/evidence").status_code == 409


def test_configuration_errors_and_auth_never_echo_credentials(client):
    secret = "DO-NOT-ECHO-THIS-SYNTHETIC-SECRET"
    result = client.post("/integrations/connections", json={"service": "invalid", "secret": secret})
    assert result.status_code == 422 and secret not in result.text
    result = client.get("/integrations/status", headers={"x-api-key": "wrong"})
    assert result.status_code == 401


@pytest.mark.parametrize("url,allow", [("http://10.20.0.2", False), ("https://example.com", False), ("https://169.254.169.254", False), ("https://8.8.8.8", False), ("https://user:pass@10.20.0.2", False), ("https://10.20.0.2/#bad", False)])
def test_private_origin_boundary(url, allow):
    with pytest.raises(private_connections.ConnectionUnavailable):
        private_connections.private_url(url, allow)


def test_calendar_explicit_timezone_and_ics_injection(client, connected, monkeypatch):
    monkeypatch.setattr(private_connections, "load", lambda name: dict(CONFIG, username="test", password="synthetic"))
    invalid = client.post("/integrations/calendar/proposals", json={"title": "Convite", "start": "2026-11-20T14:00:00", "end": "2026-11-20T15:00:00"})
    assert invalid.status_code == 422 or invalid.status_code == 503
    event = {"title": "Convite\nATTENDEE:evil", "start": "2026-11-20T14:00:00-03:00", "end": "2026-11-20T15:00:00-03:00"}
    text = calendar_bridge.render(event, str(uuid.uuid4()), "2026-11-01T00:00:00+00:00").decode()
    assert "DTSTART:20261120T170000Z" in text
    assert "\r\nATTENDEE:" not in text and "\\nATTENDEE" in text
    proposal = client.post("/integrations/calendar/proposals", json=event).json()
    calls = []
    monkeypatch.setattr(calendar_bridge, "create", lambda *args: calls.append(args) or {"status": "applied", "verified": True})
    for _ in range(2):
        result = client.post(f"/integrations/proposals/{proposal['id']}/approve", json={"digest": proposal["digest"], "consent": True})
        assert result.status_code == 200
    assert len(calls) == 1


def test_private_vault_roundtrip_outside_repo(tmp_path, monkeypatch):
    monkeypatch.setattr(private_connections, "data_directory", lambda: tmp_path)
    if __import__("os").name != "nt":
        pytest.skip("Windows DPAPI")
    private_connections.save("immich", {"key": "synthetic-private-key", "url": "https://127.0.0.1"})
    encrypted = (tmp_path / "private/immich.dpapi").read_bytes()
    assert b"synthetic-private-key" not in encrypted
    assert private_connections.load("immich")["key"] == "synthetic-private-key"


class _MemoryKeyring:
    """Backend sintético com o mesmo módulo do Secret Service; nada toca o cofre real."""
    def __init__(self):
        self.items = {}

    def get_password(self, service, name):
        return self.items.get((service, name))

    def set_password(self, service, name, value):
        self.items[(service, name)] = value


def _fake_keyring(monkeypatch, module):
    import keyring
    backend = _MemoryKeyring()
    type(backend).__module__ = module
    monkeypatch.setattr(keyring, "get_keyring", lambda: backend)
    return backend


@pytest.mark.skipif(__import__("os").name == "nt", reason="Secret Service só no Linux")
def test_private_vault_roundtrip_secret_service(tmp_path, monkeypatch):
    monkeypatch.setattr(private_connections, "data_directory", lambda: tmp_path)
    backend = _fake_keyring(monkeypatch, "keyring.backends.SecretService")
    assert private_connections.configured("immich") is False
    private_connections.save("immich", {"key": "synthetic-private-key", "url": "https://127.0.0.1"})
    assert list(backend.items) == [("agent-zero", "immich")]
    assert not list(tmp_path.rglob("*")), "nada pode ir para o disco"
    assert private_connections.configured("immich") is True
    assert private_connections.load("immich")["key"] == "synthetic-private-key"
    with pytest.raises(private_connections.ConnectionUnavailable):
        private_connections.configured("desconhecida")


@pytest.mark.skipif(__import__("os").name == "nt", reason="Secret Service só no Linux")
@pytest.mark.parametrize("module", ["keyring.backends.fail", "keyring.backends.null", "keyrings.alt.file", "keyring.backends.chainer"])
def test_private_vault_refuses_untrusted_backends(monkeypatch, module):
    backend = _fake_keyring(monkeypatch, module)
    with pytest.raises(private_connections.ConnectionUnavailable):
        private_connections.save("immich", {"key": "synthetic"})
    assert backend.items == {}
    with pytest.raises(private_connections.ConnectionUnavailable):
        private_connections.load("immich")
    assert private_connections.configured("immich") is False


def test_removed_photo_preserves_note_but_excludes_it_from_retrieval(client, connected, tmp_path):
    from core.brain import memory
    scope, first = start_scope(client)
    item = first["items"][0]
    proposal = client.post("/integrations/notes/proposals", json={"path": "convite.md", "content": "# Convite\nInformação sintética.",
        "evidence": [{"id": item["id"], "digest": item["digest"]}]}).json()
    result = client.post(f"/integrations/proposals/{proposal['id']}/approve", json={"digest": proposal["digest"], "consent": True})
    assert result.json()["status"] == "applied"
    assert memory.search(str(tmp_path), "Convite", 3)
    original = (tmp_path / "convite.md").read_bytes()
    connected["items"] = []
    connected["total"] = 0
    client.post(f"/integrations/immich/scopes/{scope}/sync")
    assert not memory.search(str(tmp_path), "Convite", 3)
    assert (tmp_path / "convite.md").read_bytes() == original


def test_read_transport_has_fixed_endpoints_and_no_redirects(monkeypatch):
    calls = []
    class Response:
        status_code = 200
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def iter_content(self, size): yield b'[]'
    class Session:
        trust_env = True
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def request(self, method, url, **kwargs):
            calls.append((method, url, kwargs, self.trust_env))
            return Response()
    monkeypatch.setattr(immich.requests, "Session", Session)
    assert immich._request(CONFIG, "GET", "/api/albums") == []
    assert calls[0][2]["allow_redirects"] is False and calls[0][3] is False
    with pytest.raises(immich.ImmichUnavailable):
        immich._request(CONFIG, "GET", "/api/assets/anything/original")


def test_postgres_connector_readonly_and_no_query_text(client, monkeypatch):
    import psycopg
    from core.integrations import postgres_diagnostics
    seen = []
    monkeypatch.setattr(private_connections, "load", lambda name: dict(CONFIG, username="reader", password="synthetic", database="test"))
    class Cursor:
        def __init__(self, rows): self.rows = rows
        def fetchone(self): return self.rows[0]
        def fetchall(self): return self.rows
    class Database:
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def rollback(self): seen.append("rollback")
        def execute(self, query):
            seen.append(query)
            if "FROM pg_roles" in query: return Cursor([(False,) * 5])
            if query.startswith("SHOW"): return Cursor([("on",)])
            if "FROM pg_stat_database" in query: return Cursor([(1, 2, 0, 10, 90, 0, 0, 0, None)])
            if "FROM pg_stat_activity" in query: return Cursor([("idle", 1)])
            if "FROM pg_locks" in query: return Cursor([(0,)])
            return Cursor([(1, 10, 0, 0, 2)])
    def connect(**kwargs):
        assert kwargs["hostaddr"] == "10.20.0.2"
        assert "default_transaction_read_only=on" in kwargs["options"]
        assert "statement_timeout=3000" in kwargs["options"]
        return Database()
    monkeypatch.setattr(psycopg, "connect", connect)
    result = client.post("/integrations/postgres/diagnostics")
    assert result.status_code == 200 and result.json()["read_only_verified"]
    assert result.json()["database"]["cache_hit_ratio"] == 0.9
    assert not any("SELECT query" in q for q in seen)


@pytest.mark.parametrize("calendar_fails", [False, True])
def test_photo_memory_calendar_workflow_verifies_partial_results(client, connected, tmp_path, monkeypatch, calendar_fails):
    scope, first = start_scope(client)
    item = first["items"][0]
    refs = [{"id": item["id"], "digest": item["digest"]}]
    payload = {"note": {"path": "fluxo.md", "content": "# Convite confirmado", "evidence": refs},
               "event": {"title": "Convite confirmado", "start": "2026-11-20T14:00:00-03:00", "end": "2026-11-20T15:00:00-03:00", "evidence": refs}}
    response = client.post("/integrations/photo-workflows", json=payload)
    assert response.status_code == 200, response.text
    proposal = response.json()
    calls = []
    def create(event, proposal_id, created):
        calls.append(event)
        assert event["connection_id"] == CONFIG["connection_id"]
        if calendar_fails:
            raise calendar_bridge.CalendarUnavailable("Simulação de interrupção.")
        return {"status": "applied", "verified": True}
    monkeypatch.setattr(calendar_bridge, "create", create)
    result = client.post(f"/integrations/proposals/{proposal['id']}/approve", json={"digest": proposal["digest"], "consent": True})
    assert result.status_code == 200, result.text
    assert result.json()["status"] == ("partial" if calendar_fails else "applied")
    assert (tmp_path / "fluxo.md").read_text(encoding="utf-8") == "# Convite confirmado"
    again = client.post(f"/integrations/proposals/{proposal['id']}/approve", json={"digest": proposal["digest"], "consent": True})
    assert again.status_code == (409 if calendar_fails else 200)
    assert len(calls) == 1
