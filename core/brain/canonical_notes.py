"""Optimistic canonical Markdown writes with private backups and incremental FTS."""
from contextlib import closing
import difflib
import hashlib
import os
from pathlib import Path, PurePosixPath
import sqlite3
import stat
import uuid

from . import brain_notes
from .memory import SENSITIVE_CONTENT
from ..runtime_paths import data_directory


class NoteConflict(Exception):
    pass


def sha(data):
    return hashlib.sha256(data).hexdigest()


def target(relative):
    root = brain_notes._root()
    parts = PurePosixPath(relative).parts
    if (not parts or relative != PurePosixPath(relative).as_posix() or "\\" in relative
            or any(p in {".", ".."} or ":" in p for p in parts)
            or PurePosixPath(relative).is_absolute() or not relative.endswith(".md")
            or parts[0] == "90-Config"):
        raise NoteConflict("Caminho de nota inválido.")
    path = root.joinpath(*parts)
    excluded = {part.casefold() for part in brain_notes.EXCLUDED_DIRS}
    reserved = {"con", "prn", "aux", "nul", *("com" + str(n) for n in range(1, 10)), *("lpt" + str(n) for n in range(1, 10))}
    if any(p.casefold() in excluded or p.endswith((".", " ")) or p.split(".")[0].casefold() in reserved for p in parts):
        raise NoteConflict("Nome de pasta ou nota não permitido.")
    for candidate in [root, *path.parents, path]:
        if candidate != root and not candidate.is_relative_to(root):
            continue
        if candidate.exists() or candidate.is_symlink():
            info = candidate.lstat()
            if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
                raise NoteConflict("Links e redirecionamentos não são permitidos.")
    if not brain_notes._allowed(path, root):
        raise NoteConflict("Nota fora do escopo permitido.")
    return path


def snapshot(relative):
    path = target(relative)
    if not path.exists():
        return {"path": relative, "sha256": None, "content": ""}
    if not path.is_file() or path.stat().st_size > 120_000:
        raise NoteConflict("Nota acima do limite de edição.")
    data = path.read_bytes()
    try:
        text = data.decode("utf-8-sig")
    except UnicodeError:
        raise NoteConflict("A nota precisa estar em UTF-8.") from None
    if SENSITIVE_CONTENT.search(text):
        raise NoteConflict("Conteúdo reservado não pode ser editado por esta ferramenta.")
    return {"path": relative, "sha256": sha(data), "content": text}


def preview(relative, content, expected):
    if len(content.encode("utf-8")) > 120_000 or SENSITIVE_CONTENT.search(content):
        raise NoteConflict("Conteúdo acima do limite ou reservado.")
    before = snapshot(relative)
    if before["sha256"] != expected:
        raise NoteConflict("A nota foi alterada. Carregue a versão atual e compare novamente.")
    return "".join(difflib.unified_diff(before["content"].splitlines(True), content.splitlines(True),
                                        fromfile="antes", tofile="depois"))[:240_000]


def _index(relative, content):
    root = brain_notes._root()
    folder = root / "90-Config"
    index = folder / "memoria.sqlite"
    for candidate in (folder, index):
        if candidate.exists() and (candidate.is_symlink() or
                getattr(candidate.lstat(), "st_file_attributes", 0) & 0x400):
            raise NoteConflict("Índice redirecionado; reindexação necessária.")
    folder.mkdir(exist_ok=True)
    with closing(sqlite3.connect(index, timeout=3)) as db:
        with db:
            db.execute('CREATE VIRTUAL TABLE IF NOT EXISTS memory USING fts5(title,body,source UNINDEXED,path UNINDEXED,ref UNINDEXED)')
            db.execute("DELETE FROM memory WHERE path=?", (relative,))
            title = brain_notes._title(content, {}, Path(relative).stem)
            db.execute("INSERT INTO memory(title,body,source,path,ref) VALUES(?,?,?,?,?)",
                       (title, content, "canonical", relative, ""))


def write(payload):
    relative, content, expected = payload["path"], payload["content"], payload["expected_sha256"]
    preview(relative, content, expected)
    path = target(relative)
    before = path.read_bytes() if path.exists() else None
    backup_id = None
    if before is not None:
        backup_id = str(uuid.uuid4()) + ".md"
        backup = data_directory() / "note-backups" / backup_id
        backup.parent.mkdir(parents=True, exist_ok=True)
        with backup.open("xb") as handle:
            handle.write(before)
            handle.flush()
            os.fsync(handle.fileno())
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name("." + uuid.uuid4().hex + ".tmp")
    data = content.encode("utf-8")
    try:
        with temporary.open("xb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        # Revalidate scope and manual-edit hash immediately before replacing.
        target(relative)
        current = sha(path.read_bytes()) if path.exists() else None
        if current != expected:
            raise NoteConflict("Edição manual detectada; a nota foi preservada.")
        if expected is None:
            # Exclusive hard link prevents racing creation from overwriting a new note.
            os.link(temporary, path)
        else:
            os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
    if sha(path.read_bytes()) != sha(data):
        raise NoteConflict("Não foi possível verificar a escrita.")
    indexed = True
    try:
        _index(relative, content)
    except (sqlite3.Error, OSError, NoteConflict):
        indexed = False
    brain_notes._cache.update(at=0.0, notes=None)
    return {"status": "applied" if indexed else "applied_index_pending", "path": relative,
            "sha256": sha(data), "backup_id": backup_id, "index_updated": indexed}
