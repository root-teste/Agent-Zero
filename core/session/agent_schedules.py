"""Agendamentos do agente: propostos pelo modelo, aprovados pelo utilizador, executados por calendário.

Cada ocorrência é reservada de forma atómica antes de correr: se duas verificações coincidirem, só
uma executa. Se o processo cair durante uma execução, ela fica como 'uncertain' e não é repetida.
"""
import logging
from datetime import timedelta

from apscheduler.schedulers.background import BackgroundScheduler
from sqlalchemy import case, func, select, update

from . import action_results
from .. import models
from ..toolbox import tools
from ..clock import utc_now
from ..database import SessionLocal
from ..logging_config import audit

logger = logging.getLogger(__name__)

MIN_INTERVAL_MINUTES = 15
MAX_INTERVAL_MINUTES = 7 * 24 * 60
MAX_ACTIVE = 20
TICK_SECONDS = 30
SCHEDULABLE = set(tools.AGENT_READ_TOOLS) | set(tools.WRITE_TOOLS)


class ScheduleConflict(Exception):
    pass


class ScheduleNotFound(Exception):
    pass


def _check_interval(minutes: int) -> int:
    if not isinstance(minutes, int) or not MIN_INTERVAL_MINUTES <= minutes <= MAX_INTERVAL_MINUTES:
        raise ValueError("Intervalo fora dos limites permitidos.")
    return minutes


def propose(db, conversation_id, tool_id: str, reason: str, interval_minutes: int):
    if tool_id not in SCHEDULABLE:
        raise ValueError("Consulta ou ação não suportada para agendamento.")
    interval = _check_interval(interval_minutes)
    title = dict((key, value[0]) for key, value in tools.available_registry().items()).get(tool_id, tool_id)
    item = models.AgentSchedule(conversation_id=conversation_id, title=f"{title} · a cada {interval} min"[:200],
                                tool_id=tool_id, reason=reason[:300], interval_minutes=interval,
                                status="proposed", created_at=utc_now())
    db.add(item)
    db.commit()
    db.refresh(item)
    return item


def _get(db, schedule_id):
    item = db.get(models.AgentSchedule, schedule_id)
    if item is None:
        raise ScheduleNotFound()
    return item


def _transition(db, schedule_id, allowed_from, values, guard=None):
    _get(db, schedule_id)
    statement = update(models.AgentSchedule).where(
        models.AgentSchedule.id == schedule_id, models.AgentSchedule.status.in_(allowed_from)
    )
    if guard is not None:
        statement = statement.where(guard)
    changed = db.execute(statement.values(**values)).rowcount
    db.commit()
    if changed != 1:
        raise ScheduleConflict()
    return db.get(models.AgentSchedule, schedule_id)


def approve(db, schedule_id: int):
    item = _get(db, schedule_id)
    active = db.query(models.AgentSchedule).filter_by(status="active").count()
    if active >= MAX_ACTIVE:
        raise ScheduleConflict()
    now = utc_now()
    return _transition(db, schedule_id, ["proposed"], {
        "status": "active", "decided_at": now,
        "next_run_at": now + timedelta(minutes=item.interval_minutes)}, guard=_has_capacity())


def _has_capacity():
    return select(func.count()).select_from(models.AgentSchedule).where(
        models.AgentSchedule.status == "active").scalar_subquery() < MAX_ACTIVE


def reject(db, schedule_id: int):
    return _transition(db, schedule_id, ["proposed"], {"status": "rejected", "decided_at": utc_now()})


def pause(db, schedule_id: int):
    return _transition(db, schedule_id, ["active"], {"status": "paused", "decided_at": utc_now()})


def resume(db, schedule_id: int):
    item = _get(db, schedule_id)
    return _transition(db, schedule_id, ["paused"], {
        "status": "active", "decided_at": utc_now(),
        "next_run_at": utc_now() + timedelta(minutes=item.interval_minutes)},
        guard=_has_capacity() & (models.AgentSchedule.last_status.is_(None) | (models.AgentSchedule.last_status != "uncertain")))


def review(db, schedule_id: int, note: str):
    """Regista verificação humana do efeito. Não retoma nem executa a agenda."""
    item = _get(db, schedule_id)
    if not isinstance(note, str) or not 5 <= len(note.strip()) <= 300:
        raise ValueError("Registe uma nota curta de verificação.")
    result = dict(item.last_result or {})
    result["review"] = {"note": note.strip(), "reviewed_at": utc_now().isoformat(), "previous_status": "uncertain"}
    changed = db.execute(update(models.AgentSchedule).where(models.AgentSchedule.id == schedule_id,
        models.AgentSchedule.status == "paused", models.AgentSchedule.last_status == "uncertain"
    ).values(last_status="reviewed", last_result=result)).rowcount
    if changed != 1:
        db.rollback()
        raise ScheduleConflict()
    db.add(models.AgentScheduleReview(schedule_id=schedule_id, occurrence_at=item.last_run_at, note=note.strip()))
    db.commit()
    db.refresh(item)
    return item


def reviews(db, schedule_id):
    _get(db, schedule_id)
    return [{"id": item.id, "note": item.note, "reviewed_at": item.reviewed_at.isoformat(),
             "occurrence_at": item.occurrence_at.isoformat() if item.occurrence_at else None}
            for item in db.execute(select(models.AgentScheduleReview).where(
                models.AgentScheduleReview.schedule_id == schedule_id).order_by(models.AgentScheduleReview.id.desc()).limit(50)).scalars()]


def cancel(db, schedule_id: int):
    return _transition(db, schedule_id, ["active", "paused"], {"status": "cancelled", "next_run_at": None,
                                                              "decided_at": utc_now()})


def run_due(now=None) -> int:
    """Executa as ocorrências vencidas. Devolve quantas foram reservadas e executadas."""
    now = now or utc_now()
    db = SessionLocal()
    executed = 0
    try:
        due = [row for row in db.execute(select(models.AgentSchedule.id, models.AgentSchedule.tool_id,
                                                models.AgentSchedule.interval_minutes,
                                                models.AgentSchedule.next_run_at).where(
            models.AgentSchedule.status == "active", models.AgentSchedule.next_run_at <= now,
            models.AgentSchedule.last_status.is_(None) | models.AgentSchedule.last_status.not_in(["running", "uncertain"]))).all()]
        for schedule_id, tool_id, interval, due_at in due:
            # Reserva atómica: só quem ainda vê este próximo horário 'vencido' avança o calendário.
            claimed = db.execute(update(models.AgentSchedule).where(
                models.AgentSchedule.id == schedule_id, models.AgentSchedule.status == "active",
                models.AgentSchedule.next_run_at == due_at,
                models.AgentSchedule.last_status.is_(None) | models.AgentSchedule.last_status.not_in(["running", "uncertain"])).values(
                next_run_at=now + timedelta(minutes=interval), last_run_at=now, last_status="running",
                last_result=None)).rowcount
            db.commit()
            if claimed != 1:
                continue
            executed += 1
            try:
                outcome = tools.run(tool_id, {})
                status, result = action_results.assess(tool_id, outcome)
                final = {"last_status": status, "last_result": result}
            except Exception:
                final = {"last_status": "uncertain" if tool_id in tools.WRITE_TOOLS else "failed",
                         "last_result": {"erro": "A execução não foi confirmada."}}
            if tool_id in tools.WRITE_TOOLS and final["last_status"] != "done":
                final["status"] = case((models.AgentSchedule.status == "active", "paused"), else_=models.AgentSchedule.status)
            completed = db.execute(update(models.AgentSchedule).where(models.AgentSchedule.id == schedule_id,
                       models.AgentSchedule.last_run_at == now, models.AgentSchedule.last_status == "running")
                       .values(**final)).rowcount
            db.commit()
            if completed == 1:
                audit.event("agent_schedule.ran", resource=f"schedule:{schedule_id}/{final['last_status']}", actor="system")
            else:
                audit.event("agent_schedule.stale_completion", resource=f"schedule:{schedule_id}", actor="system")
    finally:
        db.close()
    return executed


def reconcile(db) -> int:
    """Ao arrancar, uma ocorrência interrompida fica por verificar e a agenda é pausada até revisão.
    Não se repete a ocorrência, nem se deixam as seguintes correr sobre um efeito desconhecido."""
    changed = db.execute(update(models.AgentSchedule).where(models.AgentSchedule.last_status == "running").values(
        last_status="uncertain", status=case((models.AgentSchedule.status == "active", "paused"), else_=models.AgentSchedule.status),
        last_result={"erro": "Interrompida pelo reinício; agenda pausada até verificar o efeito."})
    ).rowcount
    changed += db.execute(update(models.AgentSchedule).where(
        models.AgentSchedule.status == "active", models.AgentSchedule.last_status == "uncertain"
    ).values(status="paused")).rowcount
    db.commit()
    return changed


def listing(db, status=None, conversation_id=None, limit=50):
    query = select(models.AgentSchedule).order_by(models.AgentSchedule.id.desc()).limit(limit)
    if status is not None:
        query = query.where(models.AgentSchedule.status == status)
    if conversation_id is not None:
        query = query.where(models.AgentSchedule.conversation_id == conversation_id)
    return list(db.execute(query).scalars())


def view(item) -> dict:
    iso = lambda value: value.isoformat() if value else None  # noqa: E731
    return {"id": item.id, "conversation_id": item.conversation_id, "title": item.title, "tool_id": item.tool_id,
            "reason": item.reason, "interval_minutes": item.interval_minutes, "status": item.status,
            "next_run_at": iso(item.next_run_at), "last_run_at": iso(item.last_run_at),
            "last_status": item.last_status, "last_result": item.last_result,
            "created_at": iso(item.created_at), "decided_at": iso(item.decided_at)}


scheduler = BackgroundScheduler(timezone="UTC")


def start():
    if not scheduler.running:
        scheduler.add_job(run_due, "interval", seconds=TICK_SECONDS, id="agent-schedules",
                          replace_existing=True, max_instances=1, coalesce=True)
        scheduler.start()


def stop():
    if scheduler.running:
        scheduler.shutdown(wait=False)
