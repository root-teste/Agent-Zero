"""Rotas somente de leitura para o segundo cérebro."""
from fastapi import APIRouter, HTTPException, Query, Request

from ..brain import brain_notes
from ..logging_config import audit
from ..guard.rate_limiter import require_general_rate

router = APIRouter(prefix="/brain", tags=["brain"])


def _guard(call):
    try:
        return call()
    except brain_notes.BrainUnavailable:
        raise HTTPException(503, "Leitura local indisponível.") from None
    except OSError:
        raise HTTPException(503, "Leitura local indisponível.") from None


@router.get("/stats")
def stats(request: Request):
    require_general_rate(request)
    return _guard(brain_notes.stats)


@router.get("/organization")
def organization(request: Request):
    require_general_rate(request)
    return _guard(brain_notes.organization)


@router.get("/notes")
def notes(request: Request, category: str | None = Query(default=None, max_length=80),
          folder: str | None = Query(default=None, max_length=160),
          q: str | None = Query(default=None, max_length=120),
          limit: int = Query(default=500, ge=1, le=2000)):
    require_general_rate(request)
    return _guard(lambda: brain_notes.list_notes(category, q, limit, folder))


@router.get("/notes/{note_id}")
def note(request: Request, note_id: str):
    require_general_rate(request)
    if len(note_id) != 16 or not all(c in "0123456789abcdef" for c in note_id):
        raise HTTPException(404, "Nota não encontrada")
    try:
        result = _guard(lambda: brain_notes.read_note(note_id))
    except KeyError:
        raise HTTPException(404, "Nota não encontrada") from None
    audit.event("brain.note.read", resource=note_id, actor="user")
    return result


@router.get("/graph")
def graph(request: Request, limit: int = Query(default=300, ge=10, le=1000)):
    require_general_rate(request)
    return _guard(lambda: brain_notes.graph(limit))
