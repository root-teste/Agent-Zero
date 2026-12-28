"""Testes para backup automático."""
import os
import tempfile
from pathlib import Path
from unittest.mock import patch
import pytest

from core.ops import backup


def test_backup_directory_defaults_to_localappdata(monkeypatch):
    monkeypatch.delenv("AGENT_ZERO_DATA_DIR", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", tempfile.gettempdir())
    path = backup.backup_directory()
    assert "AgentZero" in str(path)
    assert "backups" in str(path)


def test_backup_directory_uses_custom(monkeypatch):
    monkeypatch.setenv("AGENT_ZERO_DATA_DIR", tempfile.gettempdir())
    path = backup.backup_directory()
    assert "backups" in str(path)


def test_database_path_returns_none_for_memory():
    with patch("core.ops.backup.settings") as mock_settings:
        mock_settings.DATABASE_URL = "sqlite:///:memory:"
        assert backup.database_path() is None


def test_list_backups_empty_when_no_directory(monkeypatch, tmp_path):
    monkeypatch.setenv("AGENT_ZERO_DATA_DIR", str(tmp_path / "nonexistent"))
    result = backup.list_backups()
    assert result == []


def test_rotate_backups_keeps_limit(tmp_path):
    for i in range(5):
        (tmp_path / f"agent-zero-2026010{i}T000000Z.db").write_text(f"content-{i}")
    result = backup.rotate_backups(tmp_path, keep=3)
    assert result["removed"] == 2
    assert result["kept"] == 3
    remaining = list(tmp_path.glob("agent-zero-*.db"))
    assert len(remaining) == 3


def test_backup_failure_logs_no_internal_exception(monkeypatch, tmp_path, caplog):
    source = tmp_path / "source.db"
    source.touch()
    monkeypatch.setattr(backup, "database_path", lambda: source)
    monkeypatch.setenv("AGENT_ZERO_DATA_DIR", str(tmp_path / "data"))
    def unavailable(*args, **kwargs):
        raise OSError("private-file-and-credential-marker")
    monkeypatch.setattr(backup.sqlite3, "connect", unavailable)
    assert backup.create_backup()["status"] == "failed"
    assert "private-file-and-credential-marker" not in caplog.text


def test_setup_uses_explicit_private_data_directory(monkeypatch, tmp_path):
    import sys
    from dotenv import dotenv_values
    from core import setup
    project = tmp_path / "project"
    project.mkdir()
    monkeypatch.setattr(setup, "ROOT", project)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path / "user"))
    monkeypatch.setattr(sys, "argv", ["setup"])
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    setup.main()
    configured = dotenv_values(project / ".env")
    import os
    expected = tmp_path / "user" / (".agent-zero" if os.name == "nt" else ".local/share/agent-zero")
    assert configured["AGENT_ZERO_DATA_DIR"] == expected.as_posix()
    assert configured["DATABASE_URL"] == "sqlite:///" + (expected / "system.db").as_posix()
    if os.name != "nt":
        assert expected.stat().st_mode & 0o777 == 0o700
        assert (project / ".env").stat().st_mode & 0o777 == 0o600
    assert len(configured["SYSTEM_API_KEY"]) >= 32


@pytest.mark.skipif(os.name == "nt", reason="permissões POSIX")
def test_backup_files_and_directory_are_private(monkeypatch, tmp_path):
    import sqlite3

    source = tmp_path / "system.db"
    with sqlite3.connect(source) as connection:
        connection.execute("CREATE TABLE sample (id INTEGER)")
    target = tmp_path / "backups"
    monkeypatch.setattr(backup, "database_path", lambda: source)
    monkeypatch.setattr(backup, "backup_directory", lambda: target)
    result = backup.create_backup()
    assert result["status"] == "ok" and result["integrity_verified"] is True
    assert target.stat().st_mode & 0o777 == 0o700
    assert Path(result["path"]).stat().st_mode & 0o777 == 0o600
