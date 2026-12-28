"""Node Hub — ponto de contato dos daemons az-node (LAN/Tailscale).

Processo separado do núcleo (que fica só em loopback). Só fala com nós inscritos:
  POST /enroll     {node_id, code, capabilities}  -> {token}   (código de uso único, 30 min)
  POST /heartbeat  (X-Node-Id + Bearer)            -> {ok}
  GET  /poll?wait=25                               -> {command|null}  (long-poll, lease)
  POST /result     {id, exit_code, stdout, stderr, status}
Nenhum endpoint executa nada no núcleo; erros são genéricos.

Rodar:  python -m core.node_hub      (NODE_HUB_HOST=0.0.0.0, NODE_HUB_PORT=8078)
"""
from __future__ import annotations

import asyncio
import logging
import os

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from . import database, migrations
from .ops import maintenance_lock
from .lab import nodes

logger = logging.getLogger(__name__)
MAX_BODY = 256 * 1024
NODE_ID = r"^[A-Za-z0-9._-]{1,64}$"

app = FastAPI(title="Agente Zero — Node Hub", docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def _limits(request: Request, call_next):
    length = request.headers.get("content-length")
    if length and length.isdigit() and int(length) > MAX_BODY:
        return JSONResponse({"error": "payload grande demais"}, status_code=413)
    try:
        response = await call_next(request)
    except Exception:  # noqa: BLE001 — nunca expor detalhes
        logger.exception("node hub error")
        return JSONResponse({"error": "erro interno"}, status_code=500)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


class EnrollIn(BaseModel):
    node_id: str = Field(pattern=NODE_ID)
    code: str = Field(min_length=8, max_length=80)
    capabilities: dict = Field(default_factory=dict)


class ResultIn(BaseModel):
    id: int = Field(ge=1)
    exit_code: int | None = None
    stdout: str = Field(default="", max_length=110_000)
    stderr: str = Field(default="", max_length=110_000)
    status: str | None = Field(default=None, pattern=r"^(done|failed|timeout)$")


class HeartbeatIn(BaseModel):
    capabilities: dict = Field(default_factory=dict)


def _auth(db, node_id: str | None, authorization: str | None):
    token = (authorization or "")[7:].strip() if (authorization or "").lower().startswith("bearer ") else ""
    try:
        return nodes.authenticate(db, node_id or "", token)
    except nodes.NodeError:
        raise HTTPException(401, "não autorizado") from None


@app.get("/health")
def health():
    return {"status": "ok", "service": "node-hub"}


@app.post("/enroll")
def enroll(body: EnrollIn):
    with database.SessionLocal() as db:
        try:
            token = nodes.enroll(db, body.node_id, body.code, body.capabilities)
        except nodes.NodeError:
            raise HTTPException(403, "código inválido ou expirado") from None
    return {"token": token, "node_id": body.node_id}


@app.post("/heartbeat")
def heartbeat(body: HeartbeatIn, x_node_id: str | None = Header(default=None),
              authorization: str | None = Header(default=None)):
    with database.SessionLocal() as db:
        node = _auth(db, x_node_id, authorization)
        nodes.heartbeat(db, node, body.capabilities)
    return {"ok": True}


@app.get("/poll")
async def poll(wait: int = 25, x_node_id: str | None = Header(default=None),
               authorization: str | None = Header(default=None)):
    wait = max(0, min(int(wait), 30))
    with database.SessionLocal() as db:
        _auth(db, x_node_id, authorization)
    loop = asyncio.get_running_loop()
    deadline = loop.time() + wait
    while True:
        with database.SessionLocal() as db:
            node = _auth(db, x_node_id, authorization)
            cmd = nodes.next_command(db, node)
        if cmd or loop.time() >= deadline:
            return {"command": cmd}
        await asyncio.sleep(1.0)


@app.post("/result")
def result(body: ResultIn, x_node_id: str | None = Header(default=None),
           authorization: str | None = Header(default=None)):
    with database.SessionLocal() as db:
        node = _auth(db, x_node_id, authorization)
        try:
            nodes.report(db, node, body.id, body.exit_code, body.stdout, body.stderr, body.status)
        except nodes.NodeError:
            raise HTTPException(409, "resultado recusado") from None
    return {"ok": True}


def main() -> None:
    import uvicorn
    from .mcp_server import _ensure_console  # mesmo cuidado com pythonw (sem stdout)
    _ensure_console("node_hub")
    with maintenance_lock.hold_service_lock():
        migrations.initialize_schema(database.engine)
        host = os.getenv("NODE_HUB_HOST", "0.0.0.0")
        port = int(os.getenv("NODE_HUB_PORT", "8078"))
        uvicorn.run(app, host=host, port=port, log_level="info")


if __name__ == "__main__":
    main()
