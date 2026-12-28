import hashlib

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from core.guard import security, ui_auth
from core.config import settings


@pytest.fixture
def ui_auth_enabled(monkeypatch):
    password_hash = ui_auth.hash_password("senha-forte-123")
    monkeypatch.setattr(ui_auth, "UI_AUTH_ENABLED", True)
    monkeypatch.setattr(ui_auth, "UI_AUTH_USERNAME", "operador")
    monkeypatch.setattr(ui_auth, "UI_AUTH_PASSWORD_HASH", password_hash)
    monkeypatch.setattr(ui_auth, "UI_SESSION_SECRET", "s" * 48)
    monkeypatch.setattr(ui_auth, "UI_SESSION_TIMEOUT", 3600)
    return password_hash


@pytest.fixture
def ui_app(ui_auth_enabled):
    app = FastAPI()
    app.add_middleware(ui_auth.UIAuthMiddleware)
    app.add_middleware(ui_auth.SecurityHeadersMiddleware)
    ui_auth.setup_auth_routes(app)

    @app.get("/protected", dependencies=[Depends(security.get_api_key)])
    def protected():
        return {"ok": True}

    @app.post("/protected", dependencies=[Depends(security.get_api_key)])
    def protected_write():
        return {"ok": True}

    return app


def test_hash_password_uses_salted_pbkdf2_and_rejects_legacy_sha256():
    first = ui_auth.hash_password("segredo")
    second = ui_auth.hash_password("segredo")
    assert first.startswith("pbkdf2_sha256$")
    assert first != second
    assert ui_auth.verify_password("segredo", first)
    assert not ui_auth.verify_password("errado", first)
    legacy = hashlib.sha256(b"segredo").hexdigest()
    assert not ui_auth.verify_password("segredo", legacy)
    assert not ui_auth.verify_password("segredo", "")


def test_validate_config_requires_strong_hash_and_secret(monkeypatch):
    monkeypatch.setattr(ui_auth, "UI_AUTH_ENABLED", True)
    monkeypatch.setattr(ui_auth, "UI_AUTH_PASSWORD_HASH", hashlib.sha256(b"x").hexdigest())
    monkeypatch.setattr(ui_auth, "UI_SESSION_SECRET", "s" * 48)
    with pytest.raises(RuntimeError):
        ui_auth._validate_config()
    monkeypatch.setattr(ui_auth, "UI_AUTH_PASSWORD_HASH", ui_auth.hash_password("x"))
    monkeypatch.setattr(ui_auth, "UI_SESSION_SECRET", "curto")
    with pytest.raises(RuntimeError):
        ui_auth._validate_config()
    monkeypatch.setattr(ui_auth, "UI_SESSION_SECRET", "s" * 48)
    ui_auth._validate_config()


def test_login_page_is_accessible_but_api_remains_protected(ui_app):
    with TestClient(ui_app) as client:
        assert client.get("/login").status_code == 200
        assert client.get("/protected").status_code == 401
        # Navegação de browser é redirecionada para o login.
        browser = client.get("/protected", headers={"accept": "text/html"}, follow_redirects=False)
        assert browser.status_code == 302 and browser.headers["location"] == "/login"
        # Cliente de API com chave continua a funcionar sem sessão.
        api = client.get("/protected", headers={"x-api-key": settings.API_KEY})
        assert api.status_code == 200


def test_login_session_logout_and_csrf_enforcement(ui_app):
    with TestClient(ui_app) as client:
        assert client.get("/auth/csrf").status_code == 401
        failed = client.post("/login", data={"username": "operador", "password": "errada"})
        assert failed.status_code == 401
        ok = client.post("/login", data={"username": "operador", "password": "senha-forte-123"},
                         follow_redirects=False)
        assert ok.status_code == 302
        cookie = ok.headers["set-cookie"].lower()
        assert "httponly" in cookie and "samesite=strict" in cookie

        assert client.get("/protected").status_code == 200
        # Escrita com sessão mas sem CSRF é recusada.
        assert client.post("/protected").status_code == 403
        token_response = client.get("/auth/csrf")
        assert token_response.status_code == 200
        token = token_response.json()["csrf_token"]
        assert client.post("/protected", headers={"X-CSRF-Token": token}).status_code == 200
        # Token é de uso único.
        assert client.post("/protected", headers={"X-CSRF-Token": token}).status_code == 403

        client.get("/logout")
        assert client.get("/protected").status_code == 401


def test_login_is_rate_limited(ui_app, monkeypatch):
    monkeypatch.setattr(ui_auth, "verify_password", lambda password, password_hash: False)
    with TestClient(ui_app) as client:
        for _ in range(5):
            response = client.post("/login", data={"username": "operador", "password": "x"})
            assert response.status_code == 401
        blocked = client.post("/login", data={"username": "operador", "password": "x"})
        assert blocked.status_code == 429
        assert "retry-after" in blocked.headers


def test_expired_session_is_rejected(monkeypatch):
    monkeypatch.setattr(ui_auth, "UI_SESSION_TIMEOUT", 3600)
    manager = ui_auth.SessionManager()
    token = manager.create_session("operador")
    assert manager.validate_session(token) == "operador"
    manager._sessions[token]["expires"] = ui_auth._now() - ui_auth.timedelta(seconds=1)
    assert manager.validate_session(token) is None
