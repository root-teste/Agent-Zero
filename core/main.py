import logging
import os
from contextlib import asynccontextmanager
from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from . import database, models, migrations
from .ops import maintenance_lock, scheduler_service, queue_service
from .config import settings
from .routers import agent, agent_schedules, agent_tasks, brain, capabilities, chat, delegation, memory, notes, operations, scripts, tasks, tools, devices, network as network_router, wazuh as wazuh_router
from .guard.security import get_api_key
from .logging_config import setup_logging, audit
from .guard.rate_limiter import require_general_rate

setup_setup = False

from .routers import security_scan as security_scan_router
from .routers import observation as observation_router
from .routers import speech as speech_router
from .routers import integrations as integrations_router
from .routers import objectives as objectives_router
from .routers import orchestration as orchestration_router
from .routers import live as live_router


@asynccontextmanager
async def _service_lifespan(app):
    global setup_setup
    if not setup_setup:
        setup_logging()
        setup_setup = True
    settings.validate()
    from .ops import backup as backup_service
    backup_service.before_schema_upgrade(database.engine, migrations.LATEST)
    migrations.initialize_schema(database.engine)
    with database.SessionLocal() as db:
        queue_service.reconcile(db, restart=True)
        from .session import agent_tasks as agent_tasks_service
        agent_tasks_service.reconcile(db)
        from .session import agent_schedules as schedules_service
        schedules_service.reconcile(db)
        from .session import change_proposals
        change_proposals.reconcile(db)
        from .session import objectives
        objectives.reconcile(db)
    # Backup de segurança no arranque (não bloqueia o serviço).
    try:
        from .ops import backup
        result = backup.create_backup()
        logging.getLogger(__name__).info("Backup de arranque: %s", result.get("status", "unknown"))
    except Exception:
        logging.getLogger(__name__).warning("Falha no backup de arranque.")
    if settings.SCHEDULER_ENABLED:
        scheduler_service.start_scheduler()
    if settings.AGENT_SCHEDULER_ENABLED:
        from .session import agent_schedules as schedules_service
        schedules_service.start()
    audit.event("service.started", status="ok")
    try:
        yield
    finally:
        audit.event("service.stopping", status="ok")
        scheduler_service.stop_scheduler()
        from .session import agent_schedules as schedules_service
        schedules_service.stop()


@asynccontextmanager
async def lifespan(app):
    with maintenance_lock.hold_service_lock():
        async with _service_lifespan(app):
            yield


app = FastAPI(title="Agente Zero — núcleo local", version="0.5.0", lifespan=lifespan,
              docs_url=None, redoc_url=None, openapi_url=None)
API_AUTH = [Depends(get_api_key)]

# CORS restritivo — origens explícitas apenas
# Configurar ALLOWED_ORIGINS em .env para acesso público
# Sem origem de navegador por padrão: o Lab Hub fala com a API pelo servidor dele (ponte), não pelo browser.
ALLOWED_ORIGINS = [o.strip() for o in os.getenv("ALLOWED_ORIGINS", "").split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,  # NUNCA usar "*" em produção
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "PATCH"],
    allow_headers=["Authorization", "Content-Type", "X-API-Key"],
    expose_headers=["X-Request-ID"],
    max_age=600,
)

# Integrar autenticação UI se habilitada
try:
    from .guard import ui_auth
    if ui_auth.UI_AUTH_ENABLED:
        ui_auth._validate_config()
        app.add_middleware(ui_auth.UIAuthMiddleware)
        ui_auth.setup_auth_routes(app)
    app.add_middleware(ui_auth.SecurityHeadersMiddleware)
except ImportError:
    pass  # UI auth é opcional

API_ROUTERS = (
    tasks.router, scripts.router, notes.router, memory.router, chat.router,
    delegation.router, tools.router, operations.router, devices.router, brain.router,
    agent_tasks.router, agent_schedules.router, capabilities.router, security_scan_router.router,
    network_router.router, wazuh_router.router, observation_router.router, speech_router.router,
    integrations_router.router, objectives_router.router, orchestration_router.router,
    live_router.router,  # sessão ao vivo para a janela web do Lab Hub
)
app.include_router(agent.router, prefix="/agent", dependencies=API_AUTH)
for _router in API_ROUTERS:
    app.include_router(_router, dependencies=API_AUTH)


@app.middleware("http")
async def private_responses(request, call_next):
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@app.exception_handler(429)
async def rate_limit_handler(request, exc):
    return JSONResponse(status_code=429, content=exc.detail if hasattr(exc, "detail") else {"error": "Limite excedido"})


@app.get("/health", dependencies=API_AUTH)
def health(request: Request):
    return {
        "status": "ok",
        "version": "0.5.0",
        "script_execution_enabled": settings.EXECUTION_ENABLED,
        "scheduler_enabled": settings.SCHEDULER_ENABLED,
        "local_model_enabled": settings.LOCAL_MODEL_ENABLED,
        "wazuh_enabled": settings.WAZUH_ENABLED,
        "public_delegation_enabled": settings.PUBLIC_DELEGATION_ENABLED,
        "external_specialist_enabled": settings.EXTERNAL_SPECIALIST_ENABLED,
        "second_brain_configured": bool(settings.SECOND_BRAIN_ROOT),
    }


@app.get("/diagnostics", dependencies=API_AUTH)
def diagnostics(request: Request):
    """Diagnóstico do estado do sistema — sem conteúdo privado nem segredos."""
    require_general_rate(request)
    from .toolbox import tools as tools_module
    from .ops import backup
    from .migrations import LATEST
    from sqlalchemy import func, select
    from .database import SessionLocal
    db = SessionLocal()
    try:
        schema_version = db.query(func.max(models.SchemaRevision.version)).scalar()
        jobs_by_status = dict(db.query(models.Job.status, func.count(models.Job.id)).group_by(models.Job.status).all())
        conversations_count = db.query(func.count(models.Conversation.id)).scalar()
    finally:
        db.close()
    return {
        "version": "0.5.0",
        "schema_revision": schema_version,
        "schema_expected": LATEST,
        "config": tools_module.config_status(),
        "system": tools_module.system_snapshot(),
        "process": tools_module.process_status(),
        "storage": tools_module.storage_snapshot(),
        "time": tools_module.time_status(),
        "jobs": jobs_by_status,
        "conversations": conversations_count,
        "backups": backup.list_backups()[:5],
    }
