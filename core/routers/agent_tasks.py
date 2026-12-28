"""Tarefas do agente: listar, aprovar ou rejeitar. Nada é executado sem aprovação explícita."""
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session

from ..session import agent_tasks
from ..database import get_db
from ..logging_config import audit
from ..guard.rate_limiter import require_general_rate

router = APIRouter(prefix="/agent-tasks", tags=["agent-tasks"])


@router.get("")
def list_tasks(request: Request, conversation_id: int | None = None,
               status: str | None = Query(default=None, max_length=20),
               limit: int = Query(default=50, ge=1, le=200), db: Session = Depends(get_db)):
    require_general_rate(request)
    return [agent_tasks.view(task) for task in agent_tasks.listing(db, conversation_id, status, limit)]


@router.post("/{task_id}/approve")
def approve(request: Request, task_id: int, db: Session = Depends(get_db)):
    require_general_rate(request)
    try:
        task = agent_tasks.approve(db, task_id)
    except agent_tasks.TaskNotFound:
        raise HTTPException(404, "Tarefa não encontrada") from None
    except agent_tasks.TaskConflict:
        raise HTTPException(409, "A tarefa já foi decidida ou está em curso.") from None
    audit.event("agent_task.approved", resource=f"task:{task_id}/{task.status}", actor="user")
    return agent_tasks.view(task)


@router.post("/{task_id}/reject")
def reject(request: Request, task_id: int, db: Session = Depends(get_db)):
    require_general_rate(request)
    try:
        task = agent_tasks.reject(db, task_id)
    except agent_tasks.TaskNotFound:
        raise HTTPException(404, "Tarefa não encontrada") from None
    except agent_tasks.TaskConflict:
        raise HTTPException(409, "A tarefa já foi decidida ou está em curso.") from None
    audit.event("agent_task.rejected", resource=f"task:{task_id}", actor="user")
    return agent_tasks.view(task)
