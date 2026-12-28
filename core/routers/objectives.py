from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from sqlalchemy.orm import Session
from ..session import objectives
from ..llm import inference_metrics
from ..database import get_db
from ..guard.rate_limiter import require_general_rate
from ..logging_config import audit

router = APIRouter()


class NewObjective(BaseModel):
    model_config = ConfigDict(extra="forbid")
    conversation_id: int = Field(gt=0, strict=True)
    goal: str = Field(min_length=1, max_length=6000)
    criterion: str = Field(min_length=5, max_length=500)


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    verified: StrictBool
    note: str = Field(min_length=5, max_length=500)


def safe(action):
    try:
        return action()
    except objectives.ObjectiveNotFound:
        raise HTTPException(404, "Objetivo não encontrado.") from None
    except objectives.ObjectiveConflict:
        raise HTTPException(409, "O estado do objetivo ou das propostas não permite esta operação.") from None
    except ValueError:
        raise HTTPException(422, "Verifique o objetivo e o critério de conclusão.") from None


@router.get("/objectives")
def listing(request: Request, conversation_id: int | None = Query(None, gt=0),
            limit: int = Query(30, ge=1, le=100), db: Session = Depends(get_db)):
    require_general_rate(request)
    return objectives.listing(db, conversation_id, limit)


@router.post("/objectives")
def create(request: Request, body: NewObjective, db: Session = Depends(get_db)):
    require_general_rate(request)
    item = safe(lambda: objectives.create(db, body.conversation_id, body.goal, body.criterion))
    audit.event("objective.created", resource=f"objective:{item.id}", actor="user")
    return objectives.view(db, item, True)


@router.get("/objectives/{objective_id}")
def detail(request: Request, objective_id: int, db: Session = Depends(get_db)):
    require_general_rate(request)
    return safe(lambda: objectives.view(db, objectives.get(db, objective_id), True))


@router.post("/objectives/{objective_id}/{decision}")
def decide(request: Request, objective_id: int, decision: str, body: Decision, db: Session = Depends(get_db)):
    require_general_rate(request)
    if decision not in ("complete", "cancel"):
        raise HTTPException(404, "Operação não encontrada.")
    if body.verified is not True or len(body.note.strip()) < 5:
        raise HTTPException(422, "Confirme a revisão e registe uma nota válida.")
    item = safe(lambda: objectives.close(db, objective_id, body.note, decision == "complete"))
    audit.event("objective." + decision, resource=f"objective:{item.id}", actor="user")
    return objectives.view(db, item, True)


@router.get("/inference-metrics")
def usage(request: Request, conversation_id: int | None = Query(None, gt=0), db: Session = Depends(get_db)):
    require_general_rate(request)
    return inference_metrics.summary(db, conversation_id=conversation_id)
