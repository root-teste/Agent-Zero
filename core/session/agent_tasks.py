"""Tarefas propostas pelo agente. Só ações de escrita previstas em tools.WRITE_TOOLS entram aqui,
e só são executadas depois de aprovadas pelo utilizador, uma única vez."""
import json
import shlex
from datetime import timedelta

from sqlalchemy import select, update

from . import action_results
from ..guard import command_policy
from .. import models
from ..toolbox import tools
from ..clock import utc_now

ACTION_TTL = timedelta(hours=12)       # proposta velha não executa: o estado do lab pode ter mudado
MAX_ACTIONS_PER_TURN = 5


class TaskConflict(Exception):
    pass


class TaskNotFound(Exception):
    pass


def propose(db, conversation_id, tool_id: str, reason: str):
    if tool_id not in tools.WRITE_TOOLS:
        raise ValueError("Ação não suportada para proposta.")
    title = dict((key, value[0]) for key, value in tools.available_registry().items()).get(tool_id, tool_id)
    task = models.AgentTask(conversation_id=conversation_id, title=title[:200], tool_id=tool_id,
                            reason=reason[:300], status="proposed", created_at=utc_now())
    db.add(task)
    db.commit()
    db.refresh(task)
    return task


def _get(db, task_id):
    task = db.get(models.AgentTask, task_id)
    if task is None:
        raise TaskNotFound()
    return task


def _expired(created) -> bool:
    now = utc_now()
    if created is not None and created.tzinfo is None and now.tzinfo is not None:
        now = now.replace(tzinfo=None)
    return created is not None and now - created > ACTION_TTL


def _expire(db, item_ids) -> int:
    return db.execute(update(models.AgentTask).where(
        models.AgentTask.id.in_(list(item_ids)), models.AgentTask.status == "proposed"
    ).values(status="expired", decided_at=utc_now(),
             result={"erro": "Proposta com mais de 12 h; peça de novo ao agente para conferir o estado atual."})).rowcount


def approve(db, task_id: int):
    """Transição atómica proposed -> running. Quem perde a corrida recebe conflito, sem repetir a ação."""
    item = _get(db, task_id)
    if item.status == "proposed" and _expired(item.created_at):
        changed = _expire(db, [item.id])
        db.commit()
        if changed != 1:
            raise TaskConflict()
        return db.get(models.AgentTask, item.id)
    if item.arguments is not None:
        return _approve_action(db, item)
    if item.tool_id not in tools.WRITE_TOOLS:
        raise TaskConflict()
    claimed = db.execute(update(models.AgentTask).where(
        models.AgentTask.id == task_id, models.AgentTask.status == "proposed"
    ).values(status="running", decided_at=utc_now())).rowcount
    db.commit()
    if claimed != 1:
        raise TaskConflict()
    task = db.get(models.AgentTask, task_id)
    try:
        outcome = tools.run(task.tool_id, {})
        status, result = action_results.assess(task.tool_id, outcome)
        final = {"status": status, "result": result}
    except Exception:
        final = {"status": "uncertain", "result": {"erro": "A execução não foi confirmada; verificar o efeito antes de repetir."}}
    db.execute(update(models.AgentTask).where(models.AgentTask.id == task_id, models.AgentTask.status == "running").values(
        status=final["status"], result=final["result"], finished_at=utc_now()))
    db.commit()
    db.refresh(task)
    return task


def reject(db, task_id: int):
    _get(db, task_id)
    changed = db.execute(update(models.AgentTask).where(
        models.AgentTask.id == task_id, models.AgentTask.status == "proposed"
    ).values(status="rejected", decided_at=utc_now())).rowcount
    db.commit()
    if changed != 1:
        raise TaskConflict()
    return db.get(models.AgentTask, task_id)


def reconcile(db) -> int:
    """Ao arrancar, tarefas que ficaram em curso não são repetidas: ficam por verificar."""
    changed = db.execute(update(models.AgentTask).where(models.AgentTask.status == "running").values(
        status="uncertain", result={"erro": "Interrompida pelo reinício; verificar o efeito antes de repetir."},
        finished_at=utc_now())).rowcount
    db.commit()
    return changed


def listing(db, conversation_id=None, status=None, limit=50):
    query = select(models.AgentTask).order_by(models.AgentTask.id.desc()).limit(limit)
    if conversation_id is not None:
        query = query.where(models.AgentTask.conversation_id == conversation_id)
    if status is not None:
        query = query.where(models.AgentTask.status == status)
    return list(db.execute(query).scalars())


def view(task) -> dict:
    return {"id": task.id, "conversation_id": task.conversation_id, "title": task.title,
            "tool_id": task.tool_id, "reason": task.reason, "status": task.status,
            "risk": task.risk, "arguments": task.arguments,
            "result": task.result, "created_at": task.created_at.isoformat() if task.created_at else None,
            "decided_at": task.decided_at.isoformat() if task.decided_at else None,
            "finished_at": task.finished_at.isoformat() if task.finished_at else None}



# ---------------------------------------------------------------------------
# Ações do agente da sessão propostas no painel (Lab Hub): argumentos exatos, aprovação única, validade curta.
# ---------------------------------------------------------------------------
def describe_action(tool_id: str, args: dict) -> tuple[str, str]:
    """(título com o comando exato, detalhe) — é isto que o operador lê antes de aprovar."""
    if tool_id == "node.exec":
        return f"{args.get('host')}: $ {shlex.join(args.get('argv') or [])}", ""
    if tool_id == "node.fix":
        from ..lab import lab_tools
        try:
            plan = lab_tools.fix_plan(args.get("host", ""), args.get("playbook", ""), args.get("target", ""))
        except lab_tools.LabToolError as exc:
            return f"{args.get('host')}: correção {args.get('playbook')}", str(exc)
        steps = " ; ".join(shlex.join(step) for step in plan["steps"])
        return f"{args.get('host')}: {plan['title']}", f"{steps} — {plan.get('warning', '')}"
    if tool_id == "memory.forget":
        return f"apagar o item #{args.get('id')} da memória", ""
    if tool_id == "pentest.scan":
        return f"varredura nmap ({args.get('scan_type', 'quick')}) em {args.get('target')}", ""
    return f"{tool_id} {json.dumps(args, ensure_ascii=False)[:150]}", ""


def propose_action(db, conversation_id, tool_id: str, args: dict, risk: str, reason: str = ""):
    """Registra a ação que o agente quis executar. Mesma ação já pendente na conversa não duplica."""
    for task in listing(db, conversation_id, "proposed", 50):
        if task.tool_id == tool_id and task.arguments == args:
            return task
    title, detail = describe_action(tool_id, args)
    task = models.AgentTask(conversation_id=conversation_id, title=title[:200], tool_id=tool_id[:60],
                            reason=(detail or reason)[:300], status="proposed", arguments=args,
                            risk=(risk or "change")[:20], created_at=utc_now())
    db.add(task)
    db.commit()
    db.refresh(task)
    return task


def _succeeded(result) -> bool:
    if not isinstance(result, dict):
        return True
    if result.get("available") is False or result.get("ok") is False or result.get("rejected") \
            or result.get("completed") is False or result.get("reachable") is False:
        return False
    return result.get("status", "done") == "done"


def _summary(tool_id: str, result) -> dict:
    if not isinstance(result, dict):
        return {"resultado": command_policy.redact(str(result), 3000)}
    keep = {}
    for key in ("status", "exit_code", "completed", "error", "why", "note", "forgotten", "after", "steps"):
        if key in result:
            keep[key] = result[key]
    for key, size in (("stdout", 3000), ("stderr", 800)):
        if result.get(key):
            keep[key] = command_policy.redact(str(result[key])[-size:], size)
    if isinstance(result.get("route"), dict):
        keep["rota"] = result["route"].get("why") or result["route"].get("route")
    return json.loads(command_policy.redact(json.dumps(keep or result, ensure_ascii=False, default=str), 6000)) \
        if len(json.dumps(keep or result, ensure_ascii=False, default=str)) <= 6000 else keep


def _note_in_conversation(db, task, status: str, result: dict) -> None:
    """O resultado entra na conversa: o agente o vê no próximo pedido e você no histórico."""
    if task.conversation_id is None:
        return
    mark = "executada" if status == "done" else "FALHOU"
    body = f"Ação aprovada por você e {mark}: **{task.title}**"
    output = result.get("stdout") or result.get("error") or result.get("why") or result.get("stderr")
    if output:
        body += "\n```\n" + str(output)[-1500:] + "\n```"
    db.add(models.ChatMessage(conversation_id=task.conversation_id, role="assistant", content=body[:6000],
                              model="aprovação", sources=[{"path": f"Ação aprovada: {task.title}",
                                                           "reference": f"tarefa #{task.id}", "source_type": "tool",
                                                           "tool_id": task.tool_id, "classification": "internal"}]))
    db.commit()


def _approve_action(db, item):
    if _expired(item.created_at):
        changed = _expire(db, [item.id])
        db.commit()
        if changed != 1:
            raise TaskConflict()
        return db.get(models.AgentTask, item.id)
    claimed = db.execute(update(models.AgentTask).where(
        models.AgentTask.id == item.id, models.AgentTask.status == "proposed"
    ).values(status="running", decided_at=utc_now())).rowcount
    db.commit()
    if claimed != 1:
        raise TaskConflict()
    from . import delegate, session_agent
    task = db.get(models.AgentTask, item.id)
    try:
        tool = delegate.panel_tools().get(task.tool_id)
        if tool is None:
            raise ValueError("ferramenta não aprovável pelo painel")
        args = tool.args.model_validate(task.arguments)          # revalida: nada fora do esquema executa
        risk = tool.risk(args) if callable(tool.risk) else tool.risk
        if risk in (command_policy.DENIED, session_agent.GUI, session_agent.OSINT):
            raise ValueError(f"risco {risk} não executa pelo painel")
        session = session_agent.Session(confirm=lambda request: True)   # a aprovação foi esta, explícita
        outcome = tool.handler(session, args)
        status = "done" if _succeeded(outcome) else "failed"
        result = _summary(task.tool_id, outcome)
    except Exception as exc:  # noqa: BLE001 — nunca repetir sozinho; registrar para conferência
        status, result = "uncertain", {"erro": f"Execução não confirmada ({type(exc).__name__}: {str(exc)[:160]}). "
                                               "Verifique o efeito antes de repetir."}
    db.execute(update(models.AgentTask).where(models.AgentTask.id == task.id, models.AgentTask.status == "running")
               .values(status=status, result=result, finished_at=utc_now()))
    db.commit()
    db.refresh(task)
    try:
        _note_in_conversation(db, task, status, result)
    except Exception:  # noqa: BLE001 — a nota é cortesia; a tarefa já está registrada
        db.rollback()
    return task
