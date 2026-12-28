"""Seletor de transporte: daemon (pull) para nós inscritos e online; SSH (push) para os demais.

select(host)   -> rota recomendada e porquê
explain(host)  -> todas as rotas possíveis, com prós/contras (p/ "ajudar a escolher")
execute(...)   -> classifica risco, pede aprovação (callback), envia pela rota e devolve o resultado
"""
from __future__ import annotations

import os
import time
from typing import Callable

from ..guard import command_policy
from .. import database, models
from . import node_ssh, nodes

DAEMON, SSH, BOOTSTRAP, UNREACHABLE = "daemon", "ssh", "bootstrap", "unreachable"
_probe_cache: dict[str, tuple[float, bool]] = {}


def hub_url() -> str:
    return os.getenv("NODE_HUB_PUBLIC_URL", "https://10.20.0.104:8078")


def _ssh_ok(target: str | None) -> bool:
    if not target:
        return False
    cached = _probe_cache.get(target)
    if cached and time.monotonic() - cached[0] < 120:
        return cached[1]
    ok = node_ssh.probe(target)
    _probe_cache[target] = (time.monotonic(), ok)
    return ok


def select(db, host: str) -> dict:
    node = nodes.resolve(db, host)
    if node is None:
        return {"route": UNREACHABLE, "node": None,
                "why": "Aparelho não está no inventário nem registrado. Adicione ao ativos.json ou use /no adicionar."}
    info = nodes.describe(node)
    pref = node.transport_pref
    if pref != SSH and nodes.is_online(node):
        return {"route": DAEMON, "node": info, "why": "Daemon az-node online (heartbeat recente)."}
    if pref != DAEMON and node.os_family != "windows" and _ssh_ok(node.ssh_target):
        why = "Daemon offline/ausente; SSH com chave responde."
        if node.status != "enrolled":
            why += " Sugestão: instalar o daemon (bootstrap) para ficar permanente."
        return {"route": SSH, "node": info, "why": why}
    if node.status == "enrolled":
        return {"route": DAEMON, "node": info,
                "why": "Daemon inscrito mas sem heartbeat recente: o comando fica na fila até ele voltar."}
    if node.ssh_target:
        return {"route": UNREACHABLE, "node": info, "why": "SSH configurado mas não respondeu (desligado? chave?)."}
    return {"route": BOOTSTRAP, "node": info,
            "why": "Sem daemon e sem destino SSH. Defina NODE_SSH_USERS ou instale o az-node manualmente."}


def explain(db, host: str) -> dict:
    node = nodes.resolve(db, host)
    if node is None:
        return {"found": False, "host": host}
    options = []
    options.append({"route": DAEMON, "available": nodes.is_online(node),
                    "inscrito": node.status == "enrolled",
                    "pros": "Sem portas abertas no aparelho; funciona via Tailscale fora de casa; fila sobrevive a quedas.",
                    "contras": "Precisa do daemon instalado e rodando."})
    if node.os_family != "windows":
        options.append({"route": SSH, "available": _ssh_ok(node.ssh_target), "target": node.ssh_target,
                        "pros": "Nada instalado; usa as chaves SSH que já existem.",
                        "contras": "Precisa do .104 alcançar o aparelho e de chave sem senha."})
    if node.status != "enrolled" and node.ssh_target:
        options.append({"route": BOOTSTRAP, "available": _ssh_ok(node.ssh_target),
                        "pros": "Instala o daemon via SSH uma vez; depois vira pull.",
                        "contras": "Cria um serviço persistente no aparelho (pede aprovação)."})
    return {"found": True, "node": nodes.describe(node), "recommended": select(db, host), "options": options}


def execute(host: str, argv: list[str], *, confirm: Callable[[dict], bool], session_unlocked: bool = False,
            timeout_s: int = 60, wait_s: int = 120, requested_by: str = "session", on_line=None) -> dict:
    """Roteia e executa um comando. `confirm(pedido)` decide quando a política exige."""
    risk = command_policy.classify(argv, "linux")
    with database.SessionLocal() as db:
        route = select(db, host)
        node_info = route.get("node")
        if route["route"] in (UNREACHABLE, BOOTSTRAP) or not node_info:
            return {"ok": False, "risk": risk, "route": route}
        node = db.get(models.Node, node_info["id"])
        risk = command_policy.classify(argv, node.os_family)
        if risk == command_policy.DENIED:
            return {"ok": False, "risk": risk, "error": "Comando recusado pela política."}
        request = {"node": node.id, "address": node.address, "argv": list(argv), "risk": risk,
                   "transport": route["route"], "why": route["why"]}
        if command_policy.needs_confirmation(risk, session_unlocked) and not confirm(request):
            nodes.enqueue(db, node, argv, risk, transport=route["route"], approved=False, requested_by=requested_by)
            return {"ok": False, "risk": risk, "rejected": True}
        if route["route"] == SSH:
            cmd = nodes.enqueue(db, node, argv, risk, transport=SSH, timeout_s=timeout_s, requested_by=requested_by)
            cmd.status = "leased"
            db.commit()
            out = node_ssh.run(node.ssh_target, argv, timeout=timeout_s, on_line=on_line)
            nodes.finish(db, cmd, out["exit_code"], out["stdout"], out["stderr"], out["status"])
            return {"ok": cmd.status == "done", **nodes.result(db, cmd.id)}
        cmd = nodes.enqueue(db, node, argv, risk, transport=DAEMON, timeout_s=timeout_s, requested_by=requested_by)
        cmd_id = cmd.id
    deadline = time.monotonic() + wait_s
    while time.monotonic() < deadline:
        with database.SessionLocal() as db:
            res = nodes.result(db, cmd_id)
        if res and res["status"] not in ("queued", "leased"):
            return {"ok": res["status"] == "done", **res}
        time.sleep(1.0)
    return {"ok": False, "id": cmd_id, "status": "pending",
            "note": "Ainda na fila do daemon; consulte depois com node.result."}


def bootstrap(host: str, *, confirm: Callable[[dict], bool], new_host: bool = False) -> dict:
    """Instala o daemon por SSH num aparelho conhecido. Sempre pede aprovação."""
    with database.SessionLocal() as db:
        node = nodes.resolve(db, host)
        if node is None or not node.ssh_target:
            return {"ok": False, "error": "Aparelho sem destino SSH conhecido."}
        request = {"node": node.id, "address": node.address, "action": "instalar daemon az-node (serviço persistente)",
                   "target": node.ssh_target, "risk": command_policy.DESTRUCTIVE, "transport": SSH}
        if not confirm(request):
            return {"ok": False, "rejected": True}
        code = nodes.create_enrollment(db, node.id)
        target, node_id = node.ssh_target, node.id
    return node_ssh.bootstrap(target, hub_url(), node_id, code, new_host=new_host)
