"""Agendamentos do agente: listar e decidir. Nada corre por calendário sem aprovação explícita."""
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from ..session import agent_schedules
from ..database import get_db
from ..logging_config import audit
from ..guard.rate_limiter import require_general_rate

router = APIRouter(prefix="/agent-schedules", tags=["agent-schedules"])


class ReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    effects_checked: StrictBool
    note: str = Field(min_length=5, max_length=300)


def _decide(action, request, schedule_id, db):
    require_general_rate(request)
    try:
        item = action(db, schedule_id)
    except agent_schedules.ScheduleNotFound:
        raise HTTPException(404, "Agendamento não encontrado") from None
    except agent_schedules.ScheduleConflict:
        raise HTTPException(409, "Não é possível fazer isto neste estado, ou o limite de agendamentos ativos foi atingido.") from None
    audit.event(f"agent_schedule.{action.__name__}", resource=f"schedule:{schedule_id}", actor="user")
    return agent_schedules.view(item)


@router.get("")
def list_schedules(request: Request, status: str | None = Query(default=None, max_length=20),
                   conversation_id: int | None = None, limit: int = Query(default=50, ge=1, le=200),
                   db: Session = Depends(get_db)):
    require_general_rate(request)
    return [agent_schedules.view(item) for item in agent_schedules.listing(db, status, conversation_id, limit)]


@router.post("/{schedule_id}/approve")
def approve(request: Request, schedule_id: int, db: Session = Depends(get_db)):
    return _decide(agent_schedules.approve, request, schedule_id, db)


@router.post("/{schedule_id}/reject")
def reject(request: Request, schedule_id: int, db: Session = Depends(get_db)):
    return _decide(agent_schedules.reject, request, schedule_id, db)


@router.post("/{schedule_id}/pause")
def pause(request: Request, schedule_id: int, db: Session = Depends(get_db)):
    return _decide(agent_schedules.pause, request, schedule_id, db)


@router.post("/{schedule_id}/resume")
def resume(request: Request, schedule_id: int, db: Session = Depends(get_db)):
    return _decide(agent_schedules.resume, request, schedule_id, db)


@router.post("/{schedule_id}/review")
def review(request: Request, schedule_id: int, body: ReviewRequest, db: Session = Depends(get_db)):
    if body.effects_checked is not True:
        raise HTTPException(422, "Confirme a verificação do efeito antes de registar a revisão.")
    try:
        def record_review(connection, item_id):
            return agent_schedules.review(connection, item_id, body.note)
        return _decide(record_review, request, schedule_id, db)
    except ValueError:
        raise HTTPException(422, "Registe uma nota de verificação válida.") from None


@router.get("/{schedule_id}/reviews")
def reviews(request: Request, schedule_id: int, db: Session = Depends(get_db)):
    require_general_rate(request)
    try:
        return {"reviews": agent_schedules.reviews(db, schedule_id), "classification": "private", "external_delegation": False}
    except agent_schedules.ScheduleNotFound:
        raise HTTPException(404, "Agendamento não encontrado") from None


@router.post("/{schedule_id}/cancel")
def cancel(request: Request, schedule_id: int, db: Session = Depends(get_db)):
    return _decide(agent_schedules.cancel, request, schedule_id, db)
