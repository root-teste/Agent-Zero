from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import models
from ..ops import queue_service
from ..clock import utc_now
from ..config import settings
from ..database import get_db
from ..migrations import LATEST
from ..guard.rate_limiter import require_general_rate

router = APIRouter(prefix="/operations", dependencies=[Depends(require_general_rate)])


@router.get("/status")
def status(db: Session = Depends(get_db)):
    counts = dict(db.query(models.Job.status, func.count(models.Job.id)).group_by(models.Job.status).all())
    expired = db.query(models.Job).join(models.JobExecution, models.Job.id == models.JobExecution.job_id).filter(
        models.Job.status == "running", models.JobExecution.lease_until <= utc_now()).count()
    revision = db.query(func.max(models.SchemaRevision.version)).scalar()
    delegations = dict(db.query(models.PublicDelegation.status, func.count(models.PublicDelegation.id)).group_by(models.PublicDelegation.status).all())
    return {"classification": "internal", "jobs_by_status": counts, "expired_running": expired,
            "delegations_by_status": delegations,
            "schema_revision": revision, "schema_expected": LATEST,
            "script_execution_enabled": settings.EXECUTION_ENABLED,
            "external_delegation_enabled": settings.PUBLIC_DELEGATION_ENABLED,
            "automatic_reexecution": False}


@router.post("/reconcile")
def reconcile(db: Session = Depends(get_db)):
    return queue_service.reconcile(db)
