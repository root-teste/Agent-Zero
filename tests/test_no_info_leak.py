"""Tests that error responses do not leak internal information.

These tests validate that:
- Stack traces are never shown to the user
- Internal paths, file names, and module names are not in error messages
- Exception details from the server are generic, not technical
"""
import pytest
from unittest.mock import patch
from fastapi.testclient import TestClient
from core.main import app
from core.llm import local_model
from core.brain import memory
from core.recon import wazuh
from core.config import settings


# Patterns that should NEVER appear in user-facing error messages.
LEAK_PATTERNS = [
    "Traceback",
    "File \"",
    ".py",
    "C:\\",
    "/home/",
    "/Users/",
    "AppData",
    "site-packages",
    "line ",
    "raise ",
    "import ",
    "core.",
    "routers.",
    "sqlalchemy",
    "fastapi.",
]


def _assert_no_leaks(text):
    """Assert that no internal technical detail leaks into the response."""
    for pattern in LEAK_PATTERNS:
        assert pattern not in text, f"Leak found: '{pattern}' in: {text[:300]}"


class TestChatErrorMessages:
    """Verify chat error responses are safe."""

    def test_model_unavailable_does_not_leak_details(self, client):
        cid = client.post("/chat/conversations", json={"title": "t"}).json()["id"]
        with patch("core.llm.local_model.chat", side_effect=local_model.ModelUnavailable(
                "Internal path C:\\secret\\model\\weights.bin failed")):
            response = client.post(f"/chat/conversations/{cid}/messages", json={"content": "hello"})
        assert response.status_code == 503
        body = response.json()
        detail = body.get("detail", "")
        _assert_no_leaks(detail)
        assert "indispon" in detail.lower() or "unavailable" in detail.lower()

    def test_memory_unavailable_does_not_leak_paths(self, client):
        cid = client.post("/chat/conversations", json={"title": "t"}).json()["id"]
        with patch("core.brain.memory.search", side_effect=memory.MemoryUnavailable(
                "Index at /home/user/secret/90-Config/memoria.sqlite corrupt")):
            response = client.post(
                f"/chat/conversations/{cid}/messages",
                json={"content": "hello", "use_memory": True})
        assert response.status_code == 503
        body = response.json()
        detail = body.get("detail", "")
        _assert_no_leaks(detail)

    def test_wazuh_unavailable_does_not_leak_details(self, client):
        cid = client.post("/chat/conversations", json={"title": "t"}).json()["id"]
        with patch("core.recon.wazuh.snapshot", side_effect=wazuh.WazuhUnavailable(
                "SSH to reader@10.20.50.2 failed: Connection refused on port 22")):
            response = client.post(
                f"/chat/conversations/{cid}/messages",
                json={"content": "Wazuh estado dos sistemas"})
        assert response.status_code == 200
        content = response.json().get("content", "")
        _assert_no_leaks(content)
        assert "192.168" not in content
        assert "reader@" not in content
        assert "Connection refused" not in content


class TestMemorySearchErrors:
    """Verify memory search error responses are safe."""

    def test_memory_search_does_not_leak_paths(self, client):
        with patch("core.brain.memory.search", side_effect=memory.MemoryUnavailable(
                "Cannot open /secret/brain/90-Config/memoria.sqlite")):
            response = client.post("/memory/search", json={"query": "test"})
        assert response.status_code == 503
        detail = response.json().get("detail", "")
        _assert_no_leaks(detail)
        assert "/secret/" not in detail
        assert "memoria.sqlite" not in detail


class TestToolsErrors:
    """Verify tool error responses are safe."""

    def test_wazuh_tool_does_not_leak_details(self, client, monkeypatch):
        monkeypatch.setattr(settings, "WAZUH_ENABLED", True)
        monkeypatch.setattr(settings, "WAZUH_SSH_TARGET", "reader@10.20.50.2")
        monkeypatch.setattr(settings, "WAZUH_VM_ID", "123")
        monkeypatch.setattr(settings, "WAZUH_CONTAINER", "wazuh.manager")
        with patch("core.recon.wazuh.query", side_effect=wazuh.WazuhUnavailable(
                "Internal SSH error: ssh -o ConnectTimeout=8 reader@10.0.0.1")):
            response = client.post("/tools/wazuh.status/run", json={})
        assert response.status_code == 200
        result = response.json().get("result", {})
        error_text = result.get("error", "")
        _assert_no_leaks(error_text)
        assert "10.0.0" not in error_text
        assert "reader@" not in error_text
