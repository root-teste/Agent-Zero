"""Busca estritamente local e de leitura no índice existente do segundo cérebro."""
from pathlib import Path
from contextlib import closing
import re
import sqlite3
import hashlib
import unicodedata
from . import brain_notes

STOP_WORDS = set("a o as os de do da dos das e é em um uma para por pelo pela que qual quais quando quem como seu sua the a an of for is are what when who which how please responda apenas informe fonte projeto project".split())
SENSITIVE_CONTENT = re.compile(r'-----BEGIN [^-]*PRIVATE KEY-----|(?:\b(?:[A-Z_]*API_KEY|password|senha|access_token|refresh_token|client_secret)\s*[:=]\s*\S+)', re.I)


def _normal(word):
    return ''.join(c for c in unicodedata.normalize('NFD', word.lower()) if not unicodedata.combining(c))


def _expressions(query):
    words = list(dict.fromkeys(re.findall(r"\w+", query, re.UNICODE)))[:40]
    words = [w for w in words if _normal(w) not in STOP_WORDS]
    entity = re.search(r'\b(?:projeto|project)\s+["\']?([\w-]+)', query, re.I)
    if entity and _normal(entity[1]) not in STOP_WORDS:
        words = [entity[1]]
    if not words:
        return []
    terms = ['"'+word+'"' for word in words]
    return list(dict.fromkeys([' AND '.join(terms), ' OR '.join(terms)]))


class MemoryUnavailable(Exception):
    pass


def search(root: str | None, query: str, limit: int):
    if not root:
        raise MemoryUnavailable("Segundo cérebro ainda não configurado")
    base = Path(root).resolve()
    index = (base / "90-Config" / "memoria.sqlite").resolve()
    if not index.is_relative_to(base) or not index.is_file():
        raise MemoryUnavailable("Índice local indisponível; use a reindexação do segundo cérebro")
    expressions = _expressions(query)
    if not expressions:
        return []
    try:
        with closing(sqlite3.connect(index.as_uri() + "?mode=ro", uri=True, timeout=2)) as connection:
            # Limita o trabalho da consulta, além do número de resultados.
            connection.set_progress_handler(lambda: 1, 1_000_000)
            rows = []
            for expression in expressions:
                rows = connection.execute(
                    'SELECT title,source,path,ref,snippet(memory,1,"[","]"," … ",35) '
                    'FROM memory WHERE memory MATCH ? ORDER BY bm25(memory,8,1) LIMIT ?',
                    (expression, min(limit * 3, 60)),
                ).fetchall()
                if rows:
                    break
    except sqlite3.Error:
        raise MemoryUnavailable("Busca local indisponível; verifique o índice") from None
    results = []
    for title, source, path, reference, excerpt in rows:
        candidate = base / path
        resolved = candidate.resolve()
        if not brain_notes._allowed(candidate, base) or not resolved.is_relative_to(base):
            continue
        # O índice localiza; para Markdown existente a nota atual é a fonte do conteúdo.
        freshness, content_hash = "index_only", None
        if resolved.suffix.lower() == '.md' and resolved.is_file():
            try:
                if resolved.stat().st_size > 128 * 1024:
                    continue
                data = resolved.read_bytes()
                text = data.decode('utf-8-sig')
                if SENSITIVE_CONTENT.search(text):
                    continue
                excerpt = text[:2000]
                freshness = 'canonical_read'
                content_hash = hashlib.sha256(data).hexdigest()
            except (OSError, UnicodeError):
                continue
        if SENSITIVE_CONTENT.search(excerpt):
            continue
        # Imported evidence can become stale without deleting the user's canonical note.
        try:
            from ..session.change_proposals import memory_review_status
            review_required = memory_review_status(path, base)
        except Exception:
            # Fail closed when the provenance registry cannot be checked.
            continue
        if review_required:
            continue
        results.append({"title": title[:300], "source": source, "path": path,
                        "reference": reference, "excerpt": excerpt[:2000], "classification": "private",
                        "freshness": freshness, "content_sha256": content_hash})
        if len(results) >= limit:
            break
    return results
