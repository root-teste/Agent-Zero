"""Snapshots de trabalho, integridade e reconciliação conservadora de falhas."""
from copy import deepcopy
from datetime import timedelta
import hashlib
import json

from sqlalchemy import select, update

from .. import models
from ..clock import utc_now

LEASE_SECONDS = 90


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def enqueue(db, script, arguments):
    payload = {"content": script.content, "interpreter": script.interpreter,
               "args_schema": deepcopy(script.args_schema or {}), "args": deepcopy(arguments)}
    job = models.Job(script_id=script.id, status="pending", run_args=deepcopy(arguments))
    db.add(job)
    db.flush()
    db.add(models.JobExecution(job_id=job.id, payload=payload, payload_digest=digest(payload)))
    db.flush()
    return job


def reconcile(db, restart=False):
    """Nunca repõe execuções pendentes: o efeito no host pode já ter ocorrido."""
    now = utc_now()
    known = select(models.JobExecution.job_id)
    legacy = db.execute(update(models.Job).where(
        models.Job.status.in_(["pending", "running"]), models.Job.id.not_in(known)
    ).values(status="needs_review", stderr="Trabalho legado sem snapshot; rever antes de criar uma nova execução.")).rowcount
    expired = select(models.JobExecution.job_id).where(models.JobExecution.lease_until <= now)
    uncertain = db.execute(update(models.Job).where(
        models.Job.status == "running", models.Job.id.in_(expired)
    ).values(status="uncertain", stderr="Reserva expirou; verificar o efeito real antes de qualquer repetição.")).rowcount
    incomplete = select(models.JobExecution.job_id).where(
        models.JobExecution.lease_until.is_(None) | models.JobExecution.token_digest.is_(None))
    invalid = db.execute(update(models.Job).where(models.Job.status == "running", models.Job.id.in_(incomplete)).values(
        status="needs_review", stderr="Reserva incompleta; verificar execução antes de repetir.")).rowcount
    interrupted = 0
    if restart:
        interrupted = db.execute(update(models.PublicDelegation).where(models.PublicDelegation.status == "running").values(
            status="uncertain", result={"error": "Processo reiniciado; o envio pode já ter ocorrido", "executed": False})).rowcount
    db.commit()
    return {"legacy_needs_review": legacy, "incomplete_needs_review": invalid,
            "expired_uncertain": uncertain, "interrupted_delegations": interrupted, "automatically_requeued": 0}


def deadline():
    return utc_now() + timedelta(seconds=LEASE_SECONDS)
