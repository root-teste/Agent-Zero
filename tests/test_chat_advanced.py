"""Testes para paginação, cancelamento e streaming no chat."""
import pytest
from fastapi.testclient import TestClient
from core.main import app
from core import models
from core.database import SessionLocal


@pytest.fixture
def client():
    with TestClient(app, base_url="http://testserver") as c:
        yield c


@pytest.fixture
def auth_headers():
    from core.config import settings
    return {"x-api-key": settings.API_KEY}


def test_history_pagination_limit(auth_headers):
    from core import database, models
    from core.database import SessionLocal
    db = SessionLocal()
    try:
        conv = models.Conversation(title="Paginação")
        db.add(conv)
        db.flush()
        for i in range(5):
            db.add(models.ChatMessage(conversation_id=conv.id, role="user", content=f"msg {i}"))
        db.commit()
        from fastapi.testclient import TestClient
        from core.main import app
        with TestClient(app) as client:
            response = client.get(f"/chat/conversations/{conv.id}?limit=2", headers=auth_headers)
            assert response.status_code == 200
            data = response.json()
            assert len(data["messages"]) == 2
            assert data["has_more"] is True
            assert data["next_before"] is not None
    finally:
        db.close()


def test_conversation_delete(auth_headers):
    from core import models
    from core.database import SessionLocal
    db = SessionLocal()
    try:
        conv = models.Conversation(title="Apagar")
        db.add(conv)
        db.commit()
        conv_id = conv.id
        from fastapi.testclient import TestClient
        from core.main import app
        with TestClient(app) as client:
            response = client.delete(f"/chat/conversations/{conv_id}", headers=auth_headers)
            assert response.status_code == 200
            assert response.json()["deleted"] is True
            # Verificar que foi apagado.
            response = client.get(f"/chat/conversations/{conv_id}", headers=auth_headers)
            assert response.status_code == 404
    finally:
        db.close()


def test_cancel_no_active_generation(auth_headers):
    from fastapi.testclient import TestClient
    from core.main import app
    with TestClient(app) as client:
        response = client.post("/chat/conversations/99999/cancel", headers=auth_headers)
        assert response.status_code == 404


def test_health_includes_version(auth_headers):
    from fastapi.testclient import TestClient
    from core.main import app
    with TestClient(app) as client:
        response = client.get("/health", headers=auth_headers)
        assert response.status_code == 200
        data = response.json()
        assert data["version"] == "0.5.0"


def test_diagnostics_endpoint(auth_headers):
    from fastapi.testclient import TestClient
    from core.main import app
    with TestClient(app) as client:
        response = client.get("/diagnostics", headers=auth_headers)
        assert response.status_code == 200
        data = response.json()
        assert data["version"] == "0.5.0"
        assert "config" in data
        assert "system" in data
        assert "process" in data
