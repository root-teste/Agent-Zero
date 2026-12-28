import os
import tempfile
from pathlib import Path

# Configuração antes do import do núcleo: nunca abrir o banco do utilizador.
TEMP = tempfile.TemporaryDirectory(prefix="agent-zero-tests-")
os.environ["AGENT_ZERO_DATA_DIR"] = str(Path(TEMP.name) / "data")
os.environ["DATABASE_URL"] = f"sqlite:///{(Path(TEMP.name) / 'test.db').as_posix()}"
os.environ["SYSTEM_API_KEY"] = "test-only-" + "a" * 40
os.environ["AGENT_ZERO_ENABLE_SCHEDULER"] = "false"
os.environ["AGENT_ZERO_ENABLE_AGENT_SCHEDULER"] = "false"
os.environ["AGENT_ZERO_ENABLE_SCRIPT_EXECUTION"] = "false"
os.environ["AGENT_ZERO_ENABLE_PUBLIC_DELEGATION"] = "false"
os.environ["AGENT_ZERO_ENABLE_EXTERNAL_SPECIALIST"] = "false"
os.environ["AGENT_ZERO_ENABLE_WAZUH"] = "false"
os.environ["AGENT_ZERO_ENABLE_SEMANTIC_MEMORY"] = "false"
for variable in ("WAZUH_API_URL", "WAZUH_API_USER", "WAZUH_API_PASSWORD", "WAZUH_API_CA",
                 "WAZUH_SSH_TARGET", "WAZUH_VM_ID", "WAZUH_CONTAINER", "SECOND_BRAIN_ROOT",
                 "PUBLIC_AGENT_URL", "PUBLIC_AGENT_MODEL", "PUBLIC_AGENT_KEY"):
    os.environ[variable] = ""
os.environ["WAZUH_LEGACY_SSH_ENABLED"] = "false"
# Endereços fictícios do lab: o .env do operador (valores reais) nunca entra nos testes.
for variable, value in (("LAB_NETWORK", "10.20.0.0/24"), ("LAB_HOST_APPS", "10.20.0.109"),
                        ("LAB_HOST_SERVER2", "10.20.0.90"), ("LAB_HOST_PROXMOX", "10.20.0.103"),
                        ("LAB_HOST_DESKTOP", "10.20.0.104"), ("SCAN_ALLOWED_NETWORKS", "10.20.0.0/24"),
                        ("PAPERCLIP_URL", "http://10.20.0.109:3100"), ("NINEROUTER_URL", "http://10.20.0.90:20128/v1"),
                        ("NODE_SSH_USERS", ""), ("AGENT_FILE_ROOTS", ""), ("OLLAMA_NUM_PREDICT", "1024")):
    os.environ[variable] = value
os.environ["RATE_LIMIT_CHAT"] = "1000"
os.environ["RATE_LIMIT_GENERAL"] = "10000"
os.environ["UI_AUTH_ENABLED"] = "false"
os.environ["AZ_CHAT_ENGINE"] = "legacy"  # os testes antigos do chat exercitam o laço original
os.environ["AZ_TOOL_MODE"] = "json"      # os testes roteirizam local_model.chat; o modo nativo tem testes próprios

import pytest
from fastapi.testclient import TestClient
from core.main import app
from core import database, models
from core.config import settings
from sqlalchemy import event


@event.listens_for(database.engine, "connect")
def fast_synthetic_database(connection, _):
    # Só o banco temporário dos testes. Mantém locking/transações reais;
    # não estamos a simular durabilidade de disco perante falha elétrica.
    connection.execute("PRAGMA synchronous=OFF")


@pytest.fixture(autouse=True)
def _offline_boundaries(monkeypatch):
    import socket
    import subprocess
    from contextvars import ContextVar
    internal_pair = ContextVar("test_internal_socketpair", default=False)
    original_pair = socket.socketpair
    original_connect = socket.socket.connect
    def socketpair(*args, **kwargs):
        token = internal_pair.set(True)
        try:
            return original_pair(*args, **kwargs)
        finally:
            internal_pair.reset(token)
    def connect(sock, address):
        # Windows asyncio constructs its wake-up pipe using socketpair's loopback fallback.
        if internal_pair.get():
            return original_connect(sock, address)
        return blocked()
    def blocked(*args, **kwargs):
        raise AssertionError("Test requires an explicit network/process simulation")
    monkeypatch.setattr(socket, "socketpair", socketpair)
    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket.socket, "connect_ex", blocked)
    monkeypatch.setattr(socket, "getaddrinfo", blocked)
    monkeypatch.setattr(subprocess, "run", blocked)


@pytest.fixture(autouse=True)
def _reset_rate_limiter():
    """Limpa o rate limiter entre testes para evitar interferências."""
    from core.guard import rate_limiter, ui_auth
    rate_limiter.chat_limiter._buckets.clear()
    rate_limiter.general_limiter._buckets.clear()
    ui_auth.login_limiter._buckets.clear()
    ui_auth.csrf_protection._tokens.clear()
    ui_auth.session_manager._sessions.clear()
    yield
    rate_limiter.chat_limiter._buckets.clear()
    rate_limiter.general_limiter._buckets.clear()
    ui_auth.login_limiter._buckets.clear()
    ui_auth.csrf_protection._tokens.clear()
    ui_auth.session_manager._sessions.clear()


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(settings, "EXECUTION_ENABLED", False)
    monkeypatch.setattr(settings, "SCHEDULER_ENABLED", False)
    monkeypatch.setattr(settings, "AGENT_SCHEDULER_ENABLED", False)
    monkeypatch.setattr(settings, "PUBLIC_DELEGATION_ENABLED", False)
    monkeypatch.setattr(settings, "WAZUH_ENABLED", False)
    models.Base.metadata.drop_all(database.engine)
    with TestClient(app) as client:
        client.headers["x-api-key"] = settings.API_KEY
        yield client


def pytest_sessionfinish(session, exitstatus):
    database.engine.dispose()
    TEMP.cleanup()
