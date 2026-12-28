"""Bounded SQLite repairs only on imported copies; never accepts SQL or host paths."""
import hashlib
import os
from pathlib import Path
import shutil
import sqlite3
import time
import uuid
from contextlib import contextmanager

from . import backup
from ..runtime_paths import data_directory

MAX_BYTES = 10 * 1024 * 1024


class LabUnavailable(Exception):
    pass


def workspace(identifier):
    try:
        normalized = str(uuid.UUID(identifier))
    except (ValueError, AttributeError):
        raise LabUnavailable("Cópia de laboratório inválida.") from None
    root = data_directory() / "sqlite-lab"
    folder = root / normalized
    if folder.is_symlink() or not folder.is_dir():
        raise LabUnavailable("Cópia de laboratório indisponível.")
    return folder


def digest(path):
    if path.stat().st_size > MAX_BYTES:
        raise LabUnavailable("Banco acima do limite do laboratório.")
    return hashlib.sha256(path.read_bytes()).hexdigest()


@contextmanager
def connection(path, writable=False):
    db = sqlite3.connect(path.as_uri() + ("?mode=rw" if writable else "?mode=ro"), uri=True, timeout=2)
    deadline = time.monotonic() + 3
    db.set_progress_handler(lambda: int(time.monotonic() > deadline), 1000)
    db.execute("PRAGMA trusted_schema=OFF")
    db.enable_load_extension(False)
    try:
        yield db
    finally:
        db.close()


def import_copy(data):
    if len(data) > MAX_BYTES or not data.startswith(b"SQLite format 3\x00"):
        raise LabUnavailable("Selecione um banco SQLite de até 10 MB.")
    identifier = str(uuid.uuid4())
    folder = data_directory() / "sqlite-lab" / identifier
    folder.mkdir(parents=True)
    try:
        original = folder / "original.db"
        with original.open("xb") as handle:
            handle.write(data)
        with connection(original) as db:
            if db.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                raise LabUnavailable("Integridade da cópia não confirmada.")
        shutil.copyfile(original, folder / "working.db")
        return {"workspace_id": identifier, "sha256": digest(original), "isolated_copy": True}
    except (sqlite3.Error, OSError):
        raise LabUnavailable("Não foi possível validar a cópia SQLite.") from None


def restore_backup(backup_id):
    # IDs exclusively from the application's backup catalogue, never a submitted path.
    if backup_id not in {row["name"] for row in backup.list_backups()}:
        raise LabUnavailable("Backup não encontrado no catálogo.")
    source = backup.backup_directory() / backup_id
    if source.is_symlink() or source.stat().st_size > MAX_BYTES:
        raise LabUnavailable("Backup fora do limite deste laboratório.")
    return dict(import_copy(source.read_bytes()), restored_from=backup_id,
                production_modified=False)


def _quoted(name):
    return '"' + name.replace('"', '""') + '"'


def _diagnose(path):
    with connection(path) as db:
        integrity = db.execute("PRAGMA quick_check").fetchall() == [("ok",)]
        tables = db.execute("SELECT name,sql FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' LIMIT 51").fetchall()
        if len(tables) > 50:
            raise LabUnavailable("Mais de 50 tabelas; avaliação especializada necessária.")
        # Restrict this repair to ordinary tables; virtual tables may invoke extensions.
        if any("VIRTUAL TABLE" in (sql or "").upper() for _, sql in tables):
            raise LabUnavailable("Bancos com tabelas virtuais exigem outro procedimento.")
        shadowed_rowid = any(any(col[1].lower() in {"rowid", "oid", "_rowid_"} for col in
                                db.execute("PRAGMA table_info(" + _quoted(name) + ")")) for name, _ in tables)
        orphans = db.execute("PRAGMA foreign_key_check").fetchmany(201)
        triggers = db.execute("SELECT count(*) FROM sqlite_master WHERE type='trigger'").fetchone()[0]
        # Reject any incoming references: deleting a broken row could cause new orphans.
        incoming = set()
        for name, _ in tables:
            incoming.update(row[2].casefold() for row in db.execute("PRAGMA foreign_key_list(" + _quoted(name) + ")"))
        repairable = integrity and len(orphans) <= 200 and not triggers and not shadowed_rowid and all(
            row[1] is not None and row[0].casefold() not in incoming for row in orphans)
        return {"integrity_verified": integrity, "table_count": len(tables), "orphan_count": len(orphans),
                "orphans": [{"table": row[0], "rowid": row[1], "parent": row[2], "fk": row[3]} for row in orphans[:200]],
                "truncated": len(orphans) > 200, "repairable": bool(repairable and orphans),
                "reason": "Apenas cópia local; reparo salva backup completo antes de remover linhas órfãs."}


def diagnose(identifier):
    path = workspace(identifier) / "working.db"
    expected = digest(path)
    try:
        report = _diagnose(path)
    except sqlite3.Error:
        raise LabUnavailable("Diagnóstico indisponível para esta cópia.") from None
    if digest(path) != expected:
        raise LabUnavailable("A cópia mudou durante o diagnóstico.")
    return dict(report, workspace_id=identifier, sha256=expected)


def preview_repair(payload):
    report = diagnose(payload["workspace_id"])
    if report["sha256"] != payload["expected_sha256"] or not report["repairable"]:
        raise LabUnavailable("Reparo recusado: cópia alterada ou relações fora do escopo seguro.")
    return report


def repair(payload):
    report = preview_repair(payload)
    folder = workspace(payload["workspace_id"])
    path = folder / "working.db"
    before = folder / ("before-" + uuid.uuid4().hex + ".db")
    shutil.copyfile(path, before)
    removed = 0
    try:
        with connection(path, writable=True) as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                if digest(path) != payload["expected_sha256"]:
                    raise LabUnavailable("A cópia mudou; nenhum reparo foi aplicado.")
                unique = {(o["table"], o["rowid"]) for o in report["orphans"]}
                for table, rowid in unique:
                    removed += db.execute("DELETE FROM " + _quoted(table) + " WHERE rowid=?", (rowid,)).rowcount
                if db.execute("PRAGMA foreign_key_check").fetchall() or db.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                    raise LabUnavailable("Reparo não verificado; alterações revertidas.")
                db.commit()
            except Exception:
                db.rollback()
                raise
    except sqlite3.Error:
        raise LabUnavailable("Reparo não confirmado; consulte a cópia e o backup.") from None
    return {"status": "applied", "workspace_id": payload["workspace_id"], "rows_removed": removed,
            "backup_id": before.name, "sha256": digest(path), "integrity_verified": True,
            "foreign_keys_verified": True, "production_modified": False}
