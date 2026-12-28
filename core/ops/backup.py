"""Backup automático e verificação de integridade do banco local."""
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import logging
import os

from sqlalchemy.engine import make_url

from ..config import settings
from ..runtime_paths import data_directory, ensure_private

logger = logging.getLogger(__name__)


def before_schema_upgrade(engine, latest):
    """Pin a verified pre-migration backup outside ordinary rotation."""
    from sqlalchemy import inspect, text
    import shutil
    with engine.connect() as connection:
        inspector = inspect(connection)
        tables = inspector.get_table_names()
        if not tables:
            return
        version = connection.execute(text("SELECT max(version) FROM schema_revisions")).scalar() if "schema_revisions" in tables else 0
    if (version or 0) >= latest:
        return
    result = create_backup()
    if result.get("status") != "ok" or not result.get("integrity_verified"):
        raise RuntimeError("Atualização recusada sem um backup anterior verificado.")
    directory = backup_directory() / "pre-migration"
    ensure_private(directory)
    destination = directory / result["backup_id"]
    shutil.copyfile(Path(result["path"]), destination)
    if hasattr(os, "chmod"):
        os.chmod(destination, 0o600)


def backup_directory() -> Path:
    """Diretório de backups: <pasta de dados>/backups (%LOCALAPPDATA%/AgentZero no Windows, ~/.local/share/agent-zero no Linux)."""
    return data_directory() / "backups"


def database_path() -> Path | None:
    """Caminho do banco SQLite a partir de DATABASE_URL; None se não for SQLite."""
    url = make_url(settings.DATABASE_URL)
    if url.get_backend_name() != "sqlite" or url.database == ":memory:":
        return None
    return Path(url.database).resolve()


def create_backup() -> dict:
    """Cria cópia consistente do banco ativo e verifica com quick_check.

    Devolve metadados do backup sem conteúdo privado.
    """
    db_path = database_path()
    if db_path is None:
        return {"status": "skipped", "reason": "Banco não é SQLite local"}
    if not db_path.is_file():
        return {"status": "skipped", "reason": "Banco não encontrado"}

    target_dir = backup_directory()
    ensure_private(target_dir)

    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    target_path = target_dir / f"agent-zero-{timestamp}.db"

    try:
        # Cópia com lock para evitar escrita durante a operação.
        with closing(sqlite3.connect(str(db_path), timeout=10)) as source:
            with closing(sqlite3.connect(str(target_path))) as destination:
                source.backup(destination)
        if hasattr(os, "chmod"):
            os.chmod(target_path, 0o600)
        # Verificação de integridade.
        with closing(sqlite3.connect(str(target_path))) as check:
            result = check.execute("PRAGMA quick_check").fetchall()
        if result != [("ok",)]:
            target_path.unlink(missing_ok=True)
            return {"status": "failed", "reason": "Integridade do backup comprometida"}
        size = target_path.stat().st_size
        return {
            "status": "ok",
            "integrity_verified": True,
            "backup_id": target_path.name,
            "path": str(target_path),
            "size_bytes": size,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "prune": rotate_backups(target_dir),
        }
    except (sqlite3.Error, OSError):
        logger.warning("Falha ao criar backup local.")
        target_path.unlink(missing_ok=True)
        return {"status": "failed", "reason": "Erro interno de backup"}


def rotate_backups(directory: Path, keep: int = 7) -> dict:
    """Mantém apenas os N backups mais recentes."""
    files = sorted(directory.glob("agent-zero-*.db"), key=lambda p: p.stat().st_mtime, reverse=True)
    removed = 0
    for old in files[keep:]:
        try:
            old.unlink()
            removed += 1
        except OSError:
            pass
    return {"removed": removed, "kept": min(len(files), keep)}


def list_backups() -> list:
    """Lista backups disponíveis, sem conteúdo."""
    target_dir = backup_directory()
    if not target_dir.is_dir():
        return []
    files = sorted(target_dir.glob("agent-zero-*.db"), key=lambda p: p.stat().st_mtime, reverse=True)
    out = []
    for f in files:
        try:
            stat = f.stat()
        except OSError:
            continue
        out.append({"name": f.name, "size_bytes": stat.st_size,
                    "created_at": datetime.fromtimestamp(stat.st_mtime, timezone.utc).isoformat()})
    return out
