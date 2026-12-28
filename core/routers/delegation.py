from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import update
from sqlalchemy.orm import Session

from ..session import delegation, public_agent
from .. import models
from ..config import settings
from ..database import get_db
from ..guard.rate_limiter import require_general_rate

router = APIRouter(prefix="/delegations", dependencies=[Depends(require_general_rate)])


class Approval(BaseModel):
    model_config = ConfigDict(extra="forbid")
    packet_digest: str = Field(min_length=64, max_length=64)


def get_item(db, task_id):
    item = db.get(models.PublicDelegation, task_id)
    if item is None:
        raise HTTPException(404, "Subtarefa não encontrada")
    return item


def view(item):
    return {"id": item.id, "status": item.status, "packet": item.packet,
            "packet_digest": item.packet_digest, "result": item.result,
            "created_at": item.created_at}


@router.get("/templates")
def templates():
    return {"templates": [{"id": topic.value, "title": value["title"]} for topic, value in delegation.TEMPLATES.items()],
            "external_enabled": settings.PUBLIC_DELEGATION_ENABLED and settings.EXTERNAL_SPECIALIST_ENABLED,
            "policy": "public_catalog_only", "max_calls_per_task": 1}


@router.post("")
def prepare(task: delegation.PublicTask, db: Session = Depends(get_db)):
    packet = delegation.build_packet(task)
    item = models.PublicDelegation(packet=packet, packet_digest=delegation.digest(packet), status="prepared")
    db.add(item)
    db.commit()
    db.refresh(item)
    return view(item)


@router.get("")
def list_tasks(db: Session = Depends(get_db)):
    return [view(item) for item in db.query(models.PublicDelegation).order_by(models.PublicDelegation.id.desc()).limit(50)]


@router.post("/{task_id}/approve")
def approve(task_id: int, request: Approval, db: Session = Depends(get_db)):
    item = get_item(db, task_id)
    if item.status not in ("prepared", "approved"):
        raise HTTPException(409, "Subtarefa já iniciada; aprovação não pode ser alterada")
    if request.packet_digest != item.packet_digest or not delegation.verify_packet(item.packet, item.packet_digest):
        raise HTTPException(409, "O pacote mudou ou não pertence ao catálogo público")
    changed = db.execute(update(models.PublicDelegation).where(
        models.PublicDelegation.id == task_id,
        models.PublicDelegation.status.in_(["prepared", "approved"]),
        models.PublicDelegation.packet_digest == request.packet_digest,
    ).values(status="approved")).rowcount
    db.commit()
    if changed != 1:
        raise HTTPException(409, "Subtarefa já iniciada")
    return view(item)


@router.post("/{task_id}/dispatch")
def dispatch(task_id: int, db: Session = Depends(get_db)):
    item = get_item(db, task_id)
    if not delegation.verify_packet(item.packet, item.packet_digest):
        raise HTTPException(409, "Pacote público inválido")
    if item.status == "completed":
        return view(item)
    if item.status != "approved":
        raise HTTPException(409, "Envio exige aprovação do pacote; tentativas iniciadas não são repetidas")
    try:
        public_agent.validate_destination()
    except public_agent.DelegationUnavailable:
        raise HTTPException(403, "Envio externo indisponível. Verifique a configuração.") from None
    claimed = db.execute(update(models.PublicDelegation).where(
        models.PublicDelegation.id == task_id, models.PublicDelegation.status == "approved"
    ).values(status="running")).rowcount
    db.commit()
    if claimed != 1:
        raise HTTPException(409, "Subtarefa já iniciada")
    try:
        item.result = public_agent.send(item.packet, item.packet_digest)
        item.status = "completed"
    except public_agent.DelegationUnavailable:
        # Um timeout pode ter ocorrido após o provedor receber o pedido.
        item.status = "uncertain"
        item.result = {"error": "Resposta não confirmada; reconciliar antes de qualquer nova subtarefa", "executed": False}
    db.commit()
    return view(item)
