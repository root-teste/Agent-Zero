"""Approved SQLite restore on next launcher start, only while services are offline."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
import socket
import sqlite3
import uuid
import threading
from functools import wraps

from sqlalchemy import create_engine
from . import backup, maintenance_lock
from .. import migrations
from ..runtime_paths import data_directory


class RestoreUnavailable(Exception):
    pass


_lock = threading.RLock()


def _serial(function):
    @wraps(function)
    def run(*args, **kwargs):
        with _lock:
            return function(*args, **kwargs)
    return run


def _folder():
    folder = data_directory() / "maintenance"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _hash(path):
    if path.stat().st_size > 100 * 1024 * 1024:
        raise RestoreUnavailable("Banco acima do limite de restauração local.")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _no_journal(path):
    if any(path.with_name(path.name + suffix).exists() and path.with_name(path.name + suffix).stat().st_size
           for suffix in ("-wal", "-journal")):
        raise RestoreUnavailable("Há registros de escrita pendentes. Restauração automática recusada.")


def _save(plan):
    target = _folder() / "restore.json"
    temporary = target.with_suffix(".tmp-" + uuid.uuid4().hex)
    try:
        with temporary.open("x", encoding="utf-8") as handle:
            json.dump(plan, handle)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)


def status():
    path = _folder() / "restore.json"
    if not path.exists():
        return {"status": "none"}
    if path.stat().st_size > 16000:
        raise RestoreUnavailable("Plano de manutenção inválido.")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        raise RestoreUnavailable("Plano de manutenção indisponível.") from None


@_serial
def prepare(backup_id):
    if status()["status"] in {"approved", "applying", "uncertain"}:
        raise RestoreUnavailable("Já existe uma manutenção pendente; revise ou cancele antes de preparar outra.")
    if backup_id not in {row["name"] for row in backup.list_backups()}:
        raise RestoreUnavailable("Escolha um backup do catálogo local.")
    source = backup.backup_directory() / backup_id
    current = backup.database_path()
    if current is None or not current.is_file() or source.is_symlink():
        raise RestoreUnavailable("Banco ou backup indisponível.")
    _no_journal(current)
    _no_journal(source)
    _hash(source)
    _hash(current)
    plan_id = str(uuid.uuid4())
    staged = _folder() / (plan_id + ".db")
    # Consistent SQLite snapshot, not a raw copy of a running source.
    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True, timeout=3)) as src:
        with closing(sqlite3.connect(staged)) as dest:
            src.backup(dest)
            if dest.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                raise RestoreUnavailable("Integridade do backup não confirmada.")
    engine = create_engine("sqlite:///" + staged.as_posix())
    compatible = True
    try:
        migrations.initialize_schema(engine)  # Validate/migrate ONLY the staged copy.
    except Exception:
        compatible = False
    finally:
        engine.dispose()
    if not compatible:
        staged.unlink(missing_ok=True)
        raise RestoreUnavailable("Backup incompatível com a versão atual do agente.")
    # Read lock makes the raw-file hash consistent for rollback-journal SQLite.
    with closing(sqlite3.connect(current.as_uri() + "?mode=ro", uri=True, timeout=3)) as db:
        db.execute("BEGIN")
        db.execute("SELECT count(*) FROM sqlite_master").fetchone()
        _no_journal(current)
        expected = _hash(current)
    plan = {"id": plan_id, "status": "proposed", "backup_id": backup_id,
            "source_sha256": _hash(staged), "expected_current_sha256": expected,
            "target_digest": hashlib.sha256(str(current).encode()).hexdigest(),
            "schema_revision": migrations.LATEST,
            "expires_at": (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat(),
            "warning": "Substitui o banco ativo na próxima inicialização. Mudanças posteriores cancelam a operação. Notas Markdown externas não são restauradas."}
    _save(plan)
    return plan


@_serial
def approve(plan_id):
    plan = status()
    if plan.get("id") != plan_id or plan["status"] != "proposed":
        raise RestoreUnavailable("Plano de restauração inválido ou já decidido.")
    if datetime.fromisoformat(plan["expires_at"]) <= datetime.now(timezone.utc):
        raise RestoreUnavailable("Plano expirado; prepare e revise novamente.")
    plan["status"] = "approved"
    _save(plan)
    return plan


@_serial
def cancel():
    plan = status()
    if plan["status"] not in {"proposed", "approved"}:
        raise RestoreUnavailable("Não há plano cancelável.")
    plan["status"] = "cancelled"
    _save(plan)
    return plan


def _offline():
    for port in (8000, 8077, 8078):
        with socket.socket() as probe:
            probe.settimeout(0.5)
            if probe.connect_ex(("127.0.0.1", port)) == 0:
                raise RestoreUnavailable("Pare os serviços antes de restaurar o banco.")


@_serial
def apply_pending():
    plan = status()
    if plan["status"] in {"applying", "uncertain"}:
        raise RestoreUnavailable("Manutenção interrompida; confira o banco e a cópia anterior antes de iniciar.")
    if plan["status"] != "approved":
        return plan
    try:
        with maintenance_lock.ensure_no_writers():
            return _apply_locked(plan)
    except maintenance_lock.MaintenanceBusy:
        raise RestoreUnavailable("Pare os serviços antes de restaurar o banco.") from None


def _apply_locked(plan):
    _offline()
    current = backup.database_path()
    staged = _folder() / (str(uuid.UUID(plan["id"])) + ".db")
    if (current is None or datetime.fromisoformat(plan["expires_at"]) <= datetime.now(timezone.utc)
            or hashlib.sha256(str(current).encode()).hexdigest() != plan["target_digest"]
            or _hash(current) != plan["expected_current_sha256"] or _hash(staged) != plan["source_sha256"]):
        plan.update(status="cancelled", reason="Prazo, origem ou banco ativo mudou; nenhuma substituição foi feita.")
        _save(plan)
        return plan
    _no_journal(current)
    _no_journal(staged)
    safety = _folder() / (plan["id"] + "-before.db")
    with closing(sqlite3.connect(current.as_uri() + "?mode=ro", uri=True, timeout=3)) as src:
        with closing(sqlite3.connect(safety)) as dest:
            src.backup(dest)
            if dest.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                raise RestoreUnavailable("Não foi possível verificar a cópia anterior à restauração.")
    plan.update(status="applying", safety_backup_id=safety.name)
    _save(plan)
    temporary = current.with_name(current.name + ".restore-" + plan["id"])
    try:
        with staged.open("rb") as source, temporary.open("xb") as dest:
            import shutil
            shutil.copyfileobj(source, dest)
            dest.flush()
            os.fsync(dest.fileno())
        _offline()
        if _hash(current) != plan["expected_current_sha256"]:
            raise RestoreUnavailable("O banco mudou durante a manutenção.")
        os.replace(temporary, current)
        if _hash(current) != plan["source_sha256"]:
            raise RestoreUnavailable("Restauração não verificada.")
        plan.update(status="applied", applied_at=datetime.now(timezone.utc).isoformat(), integrity_verified=True)
        _save(plan)
        return plan
    except Exception:
        plan.update(status="uncertain", reason="Verifique o banco e a cópia anterior antes de repetir.")
        _save(plan)
        raise RestoreUnavailable("Restauração não confirmada; repetição automática bloqueada.") from None
    finally:
        temporary.unlink(missing_ok=True)
