from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from ..session import orchestration
from ..guard.rate_limiter import require_general_rate
from ..database import get_db
from .. import models
from ..integrations import paperclip_bridge

router = APIRouter(prefix="/orchestration")


class PublicPreview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    delegation_id: int = Field(gt=0, strict=True)


@router.post("/paperclip/preview")
def paperclip_preview(request: Request, body: PublicPreview, db: Session = Depends(get_db)):
    require_general_rate(request)
    item = db.get(models.PublicDelegation, body.delegation_id)
    if item is None:
        raise HTTPException(404, "Pacote público não encontrado")
    try:
        return paperclip_bridge.preview(item)
    except ValueError:
        raise HTTPException(409, "Pacote incompatível com o catálogo público") from None


@router.get("/status")
def status(request: Request):
    require_general_rate(request)
    return orchestration.status()


@router.post("/route")
def route(request: Request, body: orchestration.RouteRequest):
    require_general_rate(request)
    try:
        return orchestration.route(body)
    except ValueError:
        raise HTTPException(422, "Combinação de tarefa e pacote inválida") from None
