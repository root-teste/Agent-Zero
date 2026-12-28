from datetime import datetime
import hashlib
import secrets
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from .. import database, models, schemas
from ..ops import queue_service
from ..session import arguments
from ..clock import utc_now
from ..guard.security import require_script_execution
from ..guard.rate_limiter import require_general_rate

router = APIRouter(dependencies=[Depends(require_script_execution), Depends(require_general_rate)])

class ClaimRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    worker_id: str = Field(default="local-worker", pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,99}$")

class LeaseCredentials(ClaimRequest):
    execution_token: str = Field(min_length=43, max_length=128)

class JobReport(LeaseCredentials):
    status: Literal["success", "failed", "timeout"]
    stdout: str = Field(default="", max_length=100_000)
    stderr: str = Field(default="", max_length=100_000)
    finished_at: datetime


def authorize(db, job_id, credentials):
    job = db.get(models.Job, job_id)
    if job is None:
        raise HTTPException(404, "Trabalho não encontrado")
    execution = db.get(models.JobExecution, job_id)
    token_digest = hashlib.sha256(credentials.execution_token.encode()).hexdigest()
    if execution is None or execution.worker_id != credentials.worker_id or not execution.token_digest or not secrets.compare_digest(execution.token_digest, token_digest):
        raise HTTPException(403, "Reserva não pertence a este worker/token")
    return job, execution


@router.post("/jobs/claim")
def claim_job(db: Session = Depends(database.get_db), request: ClaimRequest | None = None):
    request = request or ClaimRequest()
    queue_service.reconcile(db)
    candidate = select(models.Job.id).where(models.Job.status == "pending",
        models.Job.id.in_(select(models.JobExecution.job_id))).order_by(models.Job.id).limit(1).scalar_subquery()
    job_id = db.execute(update(models.Job).where(models.Job.id == candidate, models.Job.status == "pending").values(
        status="running", started_at=utc_now()).returning(models.Job.id)).scalar_one_or_none()
    if job_id is None:
        db.commit()
        raise HTTPException(404, "Nenhum trabalho pendente")
    job = db.get(models.Job, job_id)
    execution = db.get(models.JobExecution, job_id)
    payload = execution.payload
    valid = (isinstance(payload, dict) and set(payload) == {"content", "interpreter", "args_schema", "args"}
             and isinstance(payload["content"], str) and isinstance(payload["args"], dict)
             and queue_service.digest(payload) == execution.payload_digest and payload["interpreter"] == "python3")
    if valid:
        try:
            arguments.validate_args(payload["args_schema"], payload["args"])
        except (ValueError, KeyError):
            valid = False
    if not valid:
        job.status = "failed"
        job.stderr = "Snapshot ou argumentos incompatíveis"
        job.finished_at = utc_now()
        db.commit()
        raise HTTPException(409, "Trabalho incompatível; marcado como falhado")
    token = secrets.token_urlsafe(32)
    execution.worker_id = request.worker_id
    execution.token_digest = hashlib.sha256(token.encode()).hexdigest()
    execution.lease_until = queue_service.deadline()
    db.commit()
    return {"job_id": job.id, "script_content": payload["content"], "run_args": payload["args"],
            "execution_token": token, "worker_id": request.worker_id,
            "lease_seconds": queue_service.LEASE_SECONDS, "lease_until": execution.lease_until}


@router.post("/jobs/{job_id}/heartbeat")
def heartbeat(job_id: int, credentials: LeaseCredentials, db: Session = Depends(database.get_db)):
    job, execution = authorize(db, job_id, credentials)
    now = utc_now()
    if job.status != "running" or execution.lease_until is None or execution.lease_until <= now:
        raise HTTPException(409, "Reserva inativa ou expirada; não pode ser renovada")
    renewed = queue_service.deadline()
    changed = db.execute(update(models.JobExecution).where(
        models.JobExecution.job_id == job_id, models.JobExecution.lease_until > now,
        models.JobExecution.job_id.in_(select(models.Job.id).where(models.Job.status == "running"))
    ).values(lease_until=renewed)).rowcount
    db.commit()
    if changed != 1:
        raise HTTPException(409, "Reserva já não está ativa")
    return {"job_id": job_id, "lease_until": renewed}


@router.post("/jobs/{job_id}/report", response_model=schemas.Job)
def report_job_status(job_id: int, report: JobReport, db: Session = Depends(database.get_db)):
    job, execution = authorize(db, job_id, report)
    report_digest = queue_service.digest(report.model_dump(mode="json", exclude={"execution_token"}))
    if execution.report_digest is not None:
        if secrets.compare_digest(execution.report_digest, report_digest):
            return job
        raise HTTPException(409, "Já existe um resultado diferente para esta execução")
    now = utc_now()
    if job.status != "running" or execution.lease_until is None or execution.lease_until <= now:
        raise HTTPException(409, "Reserva inativa/expirada; reconciliar antes de alterar o resultado")
    # O prazo e o estado são reavaliados na escrita, protegendo reports concorrentes.
    eligible = select(models.JobExecution.job_id).where(
        models.JobExecution.lease_until > now, models.JobExecution.report_digest.is_(None))
    changed = db.execute(update(models.Job).where(models.Job.id == job_id,
        models.Job.status == "running", models.Job.id.in_(eligible)).values(
        status=report.status, stdout=report.stdout, stderr=report.stderr, finished_at=now)).rowcount
    if changed != 1:
        db.rollback()
        raise HTTPException(409, "Resultado ou estado já alterado")
    execution.report_digest = report_digest
    db.commit()
    db.refresh(job)
    return job
