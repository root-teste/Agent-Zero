"""Authenticated, bounded local integration and review endpoints."""
from typing import Literal
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, SecretStr, StrictBool, ValidationError
from starlette.concurrency import run_in_threadpool

from .. import database, models
from ..integrations import immich, calendar_bridge, postgres_diagnostics
from ..brain import canonical_notes
from ..session import change_proposals
from ..guard import private_connections
from ..ops import sqlite_lab, maintenance_restore
from ..guard.rate_limiter import require_general_rate

router = APIRouter(prefix="/integrations", dependencies=[Depends(require_general_rate)])

from ..lab import service_monitors


class MonitorConnection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    service: str = Field(min_length=2, max_length=30)
    origin: str = Field(min_length=8, max_length=300)
    ca_file: str = Field(default="", max_length=400)
    allow_http: StrictBool = False
    consent: StrictBool


class MonitorDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    service: str = Field(min_length=2, max_length=30)
    consent: StrictBool


@router.get("/service-monitors")
def monitor_status():
    return service_monitors.status()


@router.post("/service-monitors")
async def monitor_configure(request: Request):
    body = await _body(request, MonitorConnection, 8000)
    if body.consent is not True:
        raise HTTPException(422, "Confirme a autorização desta consulta de disponibilidade.")
    return await run_in_threadpool(_guard, lambda: service_monitors.configure(body.service, body.origin, body.allow_http, body.ca_file))


@router.post("/service-monitors/revoke")
async def monitor_revoke(request: Request):
    body = await _body(request, MonitorDecision, 2000)
    if body.consent is not True:
        raise HTTPException(422, "Confirme a revogação.")
    return await run_in_threadpool(_guard, lambda: service_monitors.revoke(body.service))


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Connection(Input):
    service: Literal["immich", "calendar"]
    url: str = Field(min_length=8, max_length=500)
    secret: SecretStr = Field(min_length=1, max_length=4000)
    username: str = Field(default="", max_length=200)
    allow_http: bool = False
    consent: Literal[True]


class Scope(Input):
    album_id: str = Field(pattern=r"^[0-9a-fA-F-]{36}$")
    consent: Literal[True]


class EvidenceRef(Input):
    id: str = Field(pattern=r"^[0-9a-f]{64}$")
    digest: str = Field(pattern=r"^[0-9a-f]{64}$")


class Note(Input):
    path: str = Field(min_length=4, max_length=240)
    content: str = Field(max_length=60000)
    expected_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    evidence: list[EvidenceRef] = Field(default_factory=list, max_length=50)


class Event(Input):
    title: str = Field(min_length=1, max_length=200)
    start: str = Field(min_length=20, max_length=40)
    end: str = Field(min_length=20, max_length=40)
    evidence: list[EvidenceRef] = Field(default_factory=list, max_length=50)


class PhotoWorkflow(Input):
    note: Note
    event: Event


class Approval(Input):
    digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    consent: Literal[True]


class PathInput(Input):
    path: str = Field(min_length=4, max_length=240)


class CopyInput(Input):
    content_base64: str = Field(min_length=24, max_length=14_000_000)
    consent: Literal[True]


class RepairInput(Input):
    workspace_id: str = Field(pattern=r"^[0-9a-f-]{36}$")
    expected_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class BackupInput(Input):
    backup_id: str = Field(min_length=10, max_length=100)
    consent: Literal[True]


class PostgresConnection(Input):
    url: str = Field(min_length=8, max_length=500)
    database: str = Field(min_length=1, max_length=120, pattern=r"^[\w-]+$")
    username: str = Field(min_length=1, max_length=120, pattern=r"^[\w-]+$")
    secret: SecretStr = Field(min_length=1, max_length=4000)
    allow_plaintext: bool = False
    consent: Literal[True]


class RestoreApproval(Input):
    plan_id: str = Field(pattern=r"^[0-9a-f-]{36}$")
    consent: Literal[True]


async def _body(request, schema, limit=400_000):
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > limit:
            raise HTTPException(413, "Pedido acima do limite.")
    try:
        return schema.model_validate_json(body)
    except ValidationError:
        # Pydantic's default errors echo inputs, including secrets. Never return them.
        raise HTTPException(422, "Revise os campos e a autorização do pedido.") from None


def _guard(call):
    try:
        return call()
    except (immich.ImmichUnavailable, canonical_notes.NoteConflict,
            change_proposals.ProposalConflict, sqlite_lab.LabUnavailable) as exc:
        raise HTTPException(409, str(exc)) from None
    except (private_connections.ConnectionUnavailable, calendar_bridge.CalendarUnavailable, postgres_diagnostics.PostgresUnavailable, maintenance_restore.RestoreUnavailable) as exc:
        raise HTTPException(503, str(exc)) from None
    except Exception:
        raise HTTPException(503, "Operação local indisponível. Nenhum resultado foi confirmado.") from None


def _db_call(call):
    def operation():
        with database.SessionLocal() as db:
            return call(db)
    return _guard(operation)


@router.get("/status")
def status():
    return {name: {"configured": private_connections.configured(name)} for name in ("immich", "calendar", "postgres")}


@router.post("/connections")
async def configure(request: Request):
    body = await _body(request, Connection, 16_000)
    def operation():
        url = private_connections.private_url(body.url, body.allow_http)
        if body.service == "immich":
            from urllib.parse import urlsplit
            if urlsplit(url).path not in ("", "/"):
                raise private_connections.ConnectionUnavailable("Informe a raiz do Immich, sem /api.")
            values = {"url": url, "key": body.secret.get_secret_value(), "allow_http": body.allow_http}
        else:
            if not body.username:
                raise private_connections.ConnectionUnavailable("Informe o usuário da agenda.")
            values = {"url": url, "username": body.username,
                      "password": body.secret.get_secret_value(), "allow_http": body.allow_http}
        return private_connections.save(body.service, values)
    return await run_in_threadpool(_guard, operation)


@router.get("/immich/albums")
def albums():
    return _guard(immich.albums)


@router.get("/immich/scopes")
def scopes():
    def operation(db):
        config = private_connections.load("immich")
        return [{"id": s.id, "title": s.title, "album_id": s.album_id} for s in
                db.query(models.IntegrationScope).filter_by(connection_id=config["connection_id"], active=1).all()]
    return _db_call(operation)


@router.post("/immich/scopes")
async def scope(request: Request):
    body = await _body(request, Scope, 2000)
    def operation(db):
        row = immich.approve_scope(db, body.album_id)
        return {"id": row.id, "title": row.title, "pilot_limit": 50}
    return await run_in_threadpool(_db_call, operation)


@router.post("/immich/scopes/{scope_id}/sync")
def sync(scope_id: str):
    return _db_call(lambda db: immich.sync(db, scope_id))


@router.get("/immich/scopes/{scope_id}/evidence")
def evidence(scope_id: str):
    return _db_call(lambda db: immich.evidence(db, scope_id))


@router.post("/notes/snapshot")
async def snapshot(request: Request):
    body = await _body(request, PathInput, 2000)
    return await run_in_threadpool(_guard, lambda: canonical_notes.snapshot(body.path))


@router.post("/notes/proposals")
async def propose_note(request: Request):
    body = await _body(request, Note)
    return await run_in_threadpool(_db_call, lambda db: change_proposals.propose(db, "note", body.model_dump()))


@router.post("/calendar/proposals")
async def propose_event(request: Request):
    body = await _body(request, Event, 20_000)
    return await run_in_threadpool(_db_call, lambda db: change_proposals.propose(db, "calendar", body.model_dump()))


@router.post("/photo-workflows")
async def photo_workflow(request: Request):
    body = await _body(request, PhotoWorkflow)
    return await run_in_threadpool(_db_call, lambda db: change_proposals.propose(db, "photo_workflow", body.model_dump()))


@router.get("/proposals")
def proposals():
    return _db_call(lambda db: [change_proposals.describe(db, row) for row in
                               db.query(models.ChangeProposal).order_by(models.ChangeProposal.created_at.desc()).limit(100)])


@router.post("/proposals/{proposal_id}/approve")
async def approve(request: Request, proposal_id: str):
    body = await _body(request, Approval, 2000)
    return await run_in_threadpool(_db_call, lambda db: change_proposals.approve(db, proposal_id, body.digest))


@router.post("/proposals/{proposal_id}/reject")
def reject(proposal_id: str):
    def operation(db):
        count = db.query(models.ChangeProposal).filter_by(id=proposal_id, status="proposed").update({"status": "rejected"})
        db.commit()
        return {"rejected": count == 1}
    return _db_call(operation)


@router.post("/sqlite/copies")
async def upload_copy(request: Request):
    import base64
    import binascii
    body = await _body(request, CopyInput, 14_100_000)
    try:
        data = base64.b64decode(body.content_base64, validate=True)
    except binascii.Error:
        raise HTTPException(422, "Arquivo inválido.") from None
    return await run_in_threadpool(_guard, lambda: sqlite_lab.import_copy(data))


@router.get("/sqlite/copies/{workspace_id}")
def diagnose_copy(workspace_id: str):
    return _guard(lambda: sqlite_lab.diagnose(workspace_id))


@router.post("/sqlite/repair-proposals")
async def repair_proposal(request: Request):
    body = await _body(request, RepairInput, 2000)
    return await run_in_threadpool(_db_call, lambda db: change_proposals.propose(db, "sqlite_repair", body.model_dump()))


@router.get("/sqlite/backups")
def backups():
    from ..ops import backup
    return _guard(backup.list_backups)


@router.post("/sqlite/restore-copy")
async def restore_copy(request: Request):
    body = await _body(request, BackupInput, 2000)
    return await run_in_threadpool(_guard, lambda: sqlite_lab.restore_backup(body.backup_id))


@router.post("/postgres/connection")
async def postgres_connection(request: Request):
    from urllib.parse import urlsplit
    body = await _body(request, PostgresConnection, 16_000)
    def operation():
        url = private_connections.private_url(body.url, body.allow_plaintext)
        if urlsplit(url).path not in ("", "/"):
            raise private_connections.ConnectionUnavailable("Informe somente o endereço e a porta.")
        return private_connections.save("postgres", {"url": url, "database": body.database,
                                        "username": body.username, "password": body.secret.get_secret_value(),
                                        "allow_http": body.allow_plaintext})
    return await run_in_threadpool(_guard, operation)


@router.post("/postgres/diagnostics")
def postgres_diagnose():
    return _guard(postgres_diagnostics.diagnose)


@router.get("/postgres/recovery-readiness")
def recovery_readiness():
    import shutil
    return {"status": "not_ready", "executed": False,
            "local_tools": {name: bool(shutil.which(name)) for name in ("pg_ctl", "pg_verifybackup", "postgres", "docker")},
            "required": ["Cópia física base validada", "Sequência contínua de WAL até o instante solicitado",
                         "Versão PostgreSQL compatível", "Executor isolado sem acesso ao banco de produção",
                         "Exercício de recuperação com verificação de dados"],
            "reason": "Este endpoint informa requisitos; não executa nem simula uma recuperação PITR."}


@router.post("/sqlite/restore-plan")
async def restore_plan(request: Request):
    body = await _body(request, BackupInput, 2000)
    return await run_in_threadpool(_guard, lambda: maintenance_restore.prepare(body.backup_id))


@router.get("/sqlite/restore-plan")
def restore_status():
    return _guard(maintenance_restore.status)


@router.post("/sqlite/restore-plan/approve")
async def approve_restore(request: Request):
    body = await _body(request, RestoreApproval, 2000)
    return await run_in_threadpool(_guard, lambda: maintenance_restore.approve(body.plan_id))


@router.post("/sqlite/restore-plan/cancel")
def cancel_restore():
    return _guard(maintenance_restore.cancel)


@router.post("/immich/scopes/{scope_id}/revoke")
def revoke_scope(scope_id: str):
    def operation(db):
        _, scope = immich._scope(db, scope_id)
        scope.active = 0
        db.commit()
        return {"revoked": True, "notes_deleted": 0}
    return _db_call(operation)
