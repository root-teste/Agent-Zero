"""Busca por significado na memória de longo prazo (vetores gerados pelo Ollama LOCAL).

O índice é derivado e descartável: fica em <dados>/knowledge-vectors.db, separado do system.db.
Assim não há migração do banco principal, o backup não cresce e apagar o arquivo só obriga a
reindexar. Cada vetor guarda o hash do texto que o gerou; item editado, apagado ou com id
reutilizado nunca é devolvido por um vetor antigo.

Se o modelo de vetores faltar ou falhar, a memória continua a funcionar só por palavras.

    python -m core.brain.semantic status
    python -m core.brain.semantic index                  # indexa o que falta (a primeira vez demora)
    python -m core.brain.semantic compare "pergunta"     # só palavras x palavras + significado
"""
from __future__ import annotations

import hashlib
import logging
import os
import sqlite3
import sys
import threading
from contextlib import closing
from time import monotonic

import numpy as np
import requests
from sqlalchemy import select

from .. import database, models
from ..llm import local_model
from ..config import settings
from ..runtime_paths import data_directory

logger = logging.getLogger(__name__)
BATCH = 32
BACKGROUND_ITEMS = 256        # por passagem em segundo plano; o resto fica para `index` ou a próxima
BACKGROUND_EVERY = 60         # segundos entre passagens
FAILURE_PAUSE = 60            # depois de uma falha, responde só por palavras durante este tempo
MAX_QUERY_CHARS = 2000
_lock = threading.Lock()
_cache: dict = {"key": None, "ids": None, "hashes": None, "matrix": None}
_retry_at = 0.0
_next_background = 0.0


def enabled() -> bool:
    return settings.SEMANTIC_MEMORY_ENABLED and settings.LOCAL_MODEL_ENABLED


def text_hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def index_path():
    return data_directory() / "knowledge-vectors.db"


def _connect() -> sqlite3.Connection:
    path = index_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        # Vetores permitem inferir o conteúdo: mesma permissão restrita dos outros dados privados.
        os.close(os.open(path, os.O_CREAT | os.O_WRONLY, 0o600))
    conn = sqlite3.connect(path, timeout=15)
    conn.execute("CREATE TABLE IF NOT EXISTS vectors (model TEXT NOT NULL, item_id INTEGER NOT NULL, "
                 "text_hash TEXT NOT NULL, vector BLOB NOT NULL, PRIMARY KEY (model, item_id))")
    return conn


def embed(texts: list[str], timeout: float = 120) -> np.ndarray:
    """Vetores normalizados (float32), um por texto. Só fala com o Ollama em loopback."""
    local_model._ensure_ready()
    model = settings.OLLAMA_EMBED_MODEL
    if not model or "cloud" in model.lower():
        raise local_model.ModelUnavailable("Modelo de vetores local não configurado.")
    body = {"model": model, "input": texts, "truncate": True, "keep_alive": settings.OLLAMA_KEEP_ALIVE}
    if settings.OLLAMA_EMBED_CPU:
        body["options"] = {"num_gpu": 0}     # a VRAM fica toda para o modelo de conversa
    try:
        with requests.Session() as session:
            session.trust_env = False
            response = session.post(settings.OLLAMA_URL.rstrip("/") + "/api/embed", json=body,
                                    timeout=(2, timeout), allow_redirects=False)
        if response.status_code != 200:
            raise local_model.ModelUnavailable("O modelo de vetores não respondeu. Verifique se está instalado no Ollama.")
        matrix = np.asarray(response.json()["embeddings"], dtype=np.float32)
    except (requests.RequestException, ValueError, KeyError, TypeError):
        raise local_model.ModelUnavailable("Não foi possível gerar vetores no modelo local.") from None
    if matrix.ndim != 2 or matrix.shape[0] != len(texts) or not matrix.shape[1] or not np.isfinite(matrix).all():
        raise local_model.ModelUnavailable("O modelo local devolveu vetores inválidos.")
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    if not norms.all():
        raise local_model.ModelUnavailable("O modelo local devolveu vetores inválidos.")
    return matrix / norms


# ---------------------------------------------------------------------------
# Índice
# ---------------------------------------------------------------------------
def _pending(db, conn) -> tuple[list[tuple[int, str, str]], list[int], int]:
    """(itens sem vetor atual, ids de vetores órfãos, total de itens)."""
    stored = dict(conn.execute("SELECT item_id, text_hash FROM vectors WHERE model = ?",
                               (settings.OLLAMA_EMBED_MODEL,)))
    missing, total = [], 0
    for item_id, body in db.execute(select(models.KnowledgeItem.id, models.KnowledgeItem.text)
                                    .order_by(models.KnowledgeItem.id.desc())):
        total += 1
        digest = text_hash(body)
        if stored.pop(item_id, None) != digest:
            missing.append((item_id, body, digest))
    return missing, list(stored), total


def sync(db, limit: int | None = None, progress=None) -> dict:
    """Gera os vetores que faltam (mais recentes primeiro) e apaga os de itens que já não existem."""
    with closing(_connect()) as conn:
        missing, orphans, total = _pending(db, conn)
        db.rollback()      # solta a leitura do banco principal antes da parte demorada
        model = settings.OLLAMA_EMBED_MODEL
        if orphans:
            conn.executemany("DELETE FROM vectors WHERE model = ? AND item_id = ?", [(model, i) for i in orphans])
            conn.commit()
        todo = missing if limit is None else missing[:limit]
        done = 0
        for start in range(0, len(todo), BATCH):
            batch = todo[start:start + BATCH]
            vectors = embed([body for _, body, _ in batch])
            conn.executemany("INSERT OR REPLACE INTO vectors VALUES (?, ?, ?, ?)",
                             [(model, item_id, digest, vector.tobytes())
                              for (item_id, _, digest), vector in zip(batch, vectors)])
            conn.commit()      # interrompido no meio, continua daqui
            done += len(batch)
            if progress:
                progress(done, len(todo))
    return {"items": total, "indexed_now": done, "missing": len(missing) - done, "removed": len(orphans)}


def status(db) -> dict:
    result = {"enabled": enabled(), "model": settings.OLLAMA_EMBED_MODEL}
    if not index_path().exists():
        total = db.query(models.KnowledgeItem.id).count()
        return {**result, "items": total, "missing": total, "disk_bytes": 0}
    with closing(_connect()) as conn:
        missing, _, total = _pending(db, conn)
    return {**result, "items": total, "missing": len(missing), "disk_bytes": index_path().stat().st_size}


def _background() -> None:
    global _retry_at
    try:
        with database.SessionLocal() as db:
            sync(db, limit=BACKGROUND_ITEMS)
    except local_model.ModelUnavailable:
        _retry_at = monotonic() + FAILURE_PAUSE
    except Exception as exc:  # noqa: BLE001 — o índice é opcional; nunca derruba o agente
        logger.warning("Indexação da memória interrompida: %s", type(exc).__name__)
    finally:
        _lock.release()


def refresh_soon() -> None:
    """Indexa itens novos sem atrasar a resposta. Uma passagem de cada vez."""
    global _next_background
    now = monotonic()
    if now < _next_background or not _lock.acquire(blocking=False):
        return
    _next_background = now + BACKGROUND_EVERY
    try:
        threading.Thread(target=_background, name="knowledge-vectors", daemon=True).start()
    except RuntimeError:
        _lock.release()


# ---------------------------------------------------------------------------
# Busca
# ---------------------------------------------------------------------------
def _load() -> dict:
    global _cache
    stat = index_path().stat()
    key = (str(index_path()), stat.st_mtime_ns, stat.st_size, settings.OLLAMA_EMBED_MODEL)
    cached = _cache
    if cached["key"] == key:
        return cached
    with closing(_connect()) as conn:
        rows = conn.execute("SELECT item_id, text_hash, vector FROM vectors WHERE model = ?",
                            (settings.OLLAMA_EMBED_MODEL,)).fetchall()
    size = len(rows[0][2]) if rows else 0
    rows = [r for r in rows if len(r[2]) == size]
    matrix = np.frombuffer(b"".join(r[2] for r in rows), dtype=np.float32).reshape(len(rows), -1) if rows else None
    _cache = {"key": key, "ids": [r[0] for r in rows], "hashes": [r[1] for r in rows], "matrix": matrix}
    return _cache


def search(query: str, limit: int, also: list[int] = ()) -> tuple[list, dict] | None:
    """(itens parecidos, semelhança dos itens `also`), ou None se a busca por significado não está disponível.

    Itens parecidos: [(id, hash do texto indexado, semelhança)]. `also` devolve {id: (hash, semelhança)} dos
    itens pedidos que têm vetor, mesmo abaixo do limite."""
    global _retry_at
    query = query.strip()[:MAX_QUERY_CHARS]
    if not enabled() or not query or monotonic() < _retry_at:
        return None
    refresh_soon()
    try:
        if not index_path().exists():
            return None
        index = _load()
        if index["matrix"] is None:
            return None
        vector = embed([query], timeout=20)[0]
        if vector.shape[0] != index["matrix"].shape[1]:
            return None
        scores = index["matrix"] @ vector
    except local_model.ModelUnavailable:
        _retry_at = monotonic() + FAILURE_PAUSE
        return None
    except (OSError, sqlite3.Error, ValueError) as exc:
        logger.warning("Índice de significado ilegível: %s", type(exc).__name__)
        return None
    order = np.argsort(-scores)[:limit]
    wanted = set(also)
    return ([(index["ids"][i], index["hashes"][i], float(scores[i])) for i in order
             if scores[i] >= settings.SEMANTIC_MIN_SCORE],
            {item_id: (index["hashes"][i], float(scores[i])) for i, item_id in enumerate(index["ids"])
             if item_id in wanted})


def main(argv: list[str]) -> int:
    from . import knowledge
    command = argv[0] if argv else "status"
    if command not in ("status", "index", "compare") or (command == "compare" and len(argv) < 2):
        print(__doc__)
        return 2
    with database.SessionLocal() as db:
        if command == "status":
            for key, value in status(db).items():
                print(f"{key}: {value}")
        elif command == "index":
            if not enabled():
                print("Busca por significado desligada (AGENT_ZERO_ENABLE_SEMANTIC_MEMORY).")
                return 1
            try:
                out = sync(db, progress=lambda done, total: print(f"\r{done}/{total}", end="", flush=True))
            except local_model.ModelUnavailable as exc:
                print(f"\n{exc}")
                return 1
            print(f"\n{out['items']} itens, {out['indexed_now']} indexados agora, {out['removed']} vetores antigos removidos.")
        else:
            query = " ".join(argv[1:])
            for title, semantic in (("SÓ PALAVRAS", False), ("PALAVRAS + SIGNIFICADO", True)):
                out = knowledge.recall(db, query, touch=False, semantic=semantic)
                print(f"\n{title} ({out['search']})")
                for item in out["items"]:
                    print(f"  #{item['id']} {item['text'][:140]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
