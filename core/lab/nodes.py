"""Registro de nós do lab e fila de comandos (lado do núcleo).

- Nó conhecido = ativo do inventário (network_memory). Vira "enrolled" quando o daemon
  az-node troca um código de uso único por uma credencial própria (só o hash fica aqui).
- Comando: argv em lista, risco classificado em command_policy, digest do pedido.
  Só entra na fila (status queued) depois da decisão de aprovação feita pelo chamador.
- O daemon puxa com lease; resultado é idempotente por comando e expira com o lease.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
from datetime import timedelta

from sqlalchemy import select

from ..guard import command_policy
from .. import models
from ..clock import utc_now
from ..logging_config import audit

ENROLL_TTL = timedelta(minutes=30)
LEASE = timedelta(seconds=90)
ONLINE_WINDOW = timedelta(seconds=90)
MAX_OUTPUT = 100_000
MAX_TIMEOUT = 600


class NodeError(Exception):
    """Erro seguro de mostrar (sem detalhes internos)."""


def _sha(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _audit(action: str, status: str = "ok", node=None, **detail) -> None:
    """Auditoria sem segredos: recurso = nó, detalhe = chaves curtas (id/risco/transporte)."""
    audit.event(action, actor="agent-zero", resource=node, status=status,
                detail=" ".join(f"{k}={v}" for k, v in detail.items()) or None)


def _os_family(so: str | None) -> str:
    s = (so or "").lower()
    if "windows" in s:
        return "windows"
    if "mac" in s or "darwin" in s:
        return "darwin"
    if "android" in s:
        return "android"
    return "linux"


def _ssh_users() -> dict[str, str]:
    """NODE_SSH_USERS="10.20.0.90=serv,10.20.0.109=root" (sem segredos: só o usuário)."""
    raw = os.getenv("NODE_SSH_USERS", "")
    out = {}
    for part in raw.split(","):
        if "=" in part:
            host, user = part.split("=", 1)
            if host.strip() and user.strip():
                out[host.strip()] = user.strip()
    return out


def sync_from_inventory(db) -> dict:
    """Cria/atualiza nós a partir do inventário (não mexe em credenciais)."""
    from . import network_memory
    inv = network_memory.inventory()
    if not inv.get("available"):
        return {"synced": 0, "error": inv.get("error")}
    users = _ssh_users()
    count = 0
    for asset in inv["assets"]:
        node_id = str(asset["id"])[:64]
        ip = asset.get("ip") or asset.get("tailscale_ip")
        node = db.get(models.Node, node_id)
        if node is None:
            node = models.Node(id=node_id, name=(asset.get("nome") or node_id)[:120], capabilities={})
            db.add(node)
        node.name = (asset.get("nome") or node.name)[:120]
        node.os_family = _os_family(asset.get("so"))
        node.address = ip
        if ip and ip in users and not node.ssh_target:
            node.ssh_target = f"{users[ip]}@{ip}"
        count += 1
    db.commit()
    return {"synced": count}


_FULL_IP = __import__("re").compile(r"[\d.]{7,15}")
_LAST_OCTET = __import__("re").compile(r"(?:^|\s)\.(\d{1,3})$|^(\d{1,3})$")


def resolve(db, host: str) -> models.Node | None:
    """Acha o nó por id, IP, ssh_target ou nome parcial."""
    needle = (host or "").strip()
    if not needle:
        return None
    node = db.get(models.Node, needle)
    if node:
        return node
    rows = db.execute(select(models.Node)).scalars().all()
    for n in rows:
        if needle in (n.address, n.ssh_target):
            return n
    lowered = needle.lower()
    # Atalho pelo último octeto: ".90", "90" ou "servidor .90" -> endereço que termina em .90
    if not _FULL_IP.fullmatch(lowered):
        m = _LAST_OCTET.search(lowered)
        if m:
            octet = m.group(1) or m.group(2)
            tail = [n for n in rows if (n.address or "").endswith("." + octet)]
            if len(tail) == 1:
                return tail[0]
    matches = [n for n in rows if lowered in n.name.lower() or lowered in n.id.lower()]
    return matches[0] if len(matches) == 1 else None


def is_online(node: models.Node) -> bool:
    return bool(node.token_digest and node.status == "enrolled" and node.last_seen
                and utc_now() - node.last_seen <= ONLINE_WINDOW)


def describe(node: models.Node) -> dict:
    return {"id": node.id, "name": node.name, "os": node.os_family, "address": node.address,
            "ssh": bool(node.ssh_target), "status": node.status, "online": is_online(node),
            "last_seen": node.last_seen.isoformat() if node.last_seen else None,
            "transport_pref": node.transport_pref, "capabilities": node.capabilities or {}}


def list_nodes(db) -> list[dict]:
    return [describe(n) for n in db.execute(select(models.Node).order_by(models.Node.id)).scalars()]


# ---------------------------------------------------------------------------
# Inscrição do daemon
# ---------------------------------------------------------------------------
def create_enrollment(db, node_id: str) -> str:
    """Gera um código de uso único (30 min) para o daemon do nó. Devolve o código em claro UMA vez."""
    node = db.get(models.Node, node_id)
    if node is None:
        raise NodeError("Nó desconhecido.")
    code = "azn-" + secrets.token_urlsafe(18)
    node.enroll_digest = _sha(code)
    node.enroll_expires_at = utc_now() + ENROLL_TTL
    node.status = "enrolling" if node.status != "enrolled" else node.status
    db.commit()
    _audit("node.enroll_code", node=node_id, status="ok")
    return code


def enroll(db, node_id: str, code: str, capabilities: dict | None = None) -> str:
    """Troca o código por uma credencial permanente do nó. Só o hash fica no banco."""
    node = db.get(models.Node, node_id)
    if (node is None or not node.enroll_digest or not node.enroll_expires_at
            or utc_now() > node.enroll_expires_at
            or not hmac.compare_digest(node.enroll_digest, _sha(code or ""))):
        _audit("node.enroll", node=str(node_id)[:64], status="denied")
        raise NodeError("Código de inscrição inválido ou expirado.")
    token = "aznt-" + secrets.token_urlsafe(32)
    node.token_digest = _sha(token)
    node.enroll_digest = None
    node.enroll_expires_at = None
    node.enrolled_at = node.last_seen = utc_now()
    node.status = "enrolled"
    node.capabilities = _clean_caps(capabilities)
    db.commit()
    _audit("node.enroll", node=node_id, status="ok")
    return token


def _clean_caps(caps) -> dict:
    if not isinstance(caps, dict):
        return {}
    allowed = {"os", "hostname", "python", "user", "arch", "gui", "version"}
    return {k: str(v)[:80] for k, v in caps.items() if k in allowed}


def authenticate(db, node_id: str, token: str) -> models.Node:
    node = db.get(models.Node, node_id) if node_id else None
    if (node is None or node.status != "enrolled" or not node.token_digest
            or not hmac.compare_digest(node.token_digest, _sha(token or ""))):
        raise NodeError("Não autorizado.")
    return node


def revoke(db, node_id: str) -> None:
    node = db.get(models.Node, node_id)
    if node:
        node.token_digest = None
        node.status = "revoked"
        db.commit()
        _audit("node.revoke", node=node_id, status="ok")


# ---------------------------------------------------------------------------
# Comandos
# ---------------------------------------------------------------------------
def command_digest(node_id: str, argv: list[str]) -> str:
    return _sha(json.dumps({"node": node_id, "argv": argv}, ensure_ascii=False, sort_keys=True))


def enqueue(db, node: models.Node, argv: list[str], risk: str, transport: str = "daemon",
            timeout_s: int = 60, requested_by: str = "session", approved: bool = True) -> models.NodeCommand:
    """Põe um comando JÁ APROVADO na fila (a aprovação é responsabilidade de quem chama)."""
    argv = command_policy.normalize(argv)
    if risk == command_policy.DENIED:
        raise NodeError("Comando recusado pela política.")
    cmd = models.NodeCommand(
        node_id=node.id, argv=argv, risk=risk, transport=transport,
        status="queued" if approved else "rejected", requested_by=requested_by[:60],
        timeout_s=max(1, min(int(timeout_s or 60), MAX_TIMEOUT)),
        approved_at=utc_now() if approved else None, digest=command_digest(node.id, argv))
    db.add(cmd)
    db.commit()
    db.refresh(cmd)
    _audit("node.command", node=node.id, command=cmd.id, risk=risk, transport=transport,
                status=cmd.status)
    return cmd


def _expire(db, node_id: str) -> None:
    now = utc_now()
    stale = db.execute(select(models.NodeCommand).where(
        models.NodeCommand.node_id == node_id, models.NodeCommand.status == "leased",
        models.NodeCommand.lease_until < now)).scalars().all()
    for cmd in stale:
        cmd.status = "uncertain"  # nunca re-executa sozinho
        cmd.finished_at = now
    if stale:
        db.commit()


def heartbeat(db, node: models.Node, capabilities: dict | None = None) -> None:
    node.last_seen = utc_now()
    if capabilities:
        node.capabilities = _clean_caps(capabilities)
    db.commit()


def next_command(db, node: models.Node) -> dict | None:
    """Entrega o próximo comando aprovado ao daemon, com lease."""
    node.last_seen = utc_now()
    _expire(db, node.id)
    cmd = db.execute(select(models.NodeCommand).where(
        models.NodeCommand.node_id == node.id, models.NodeCommand.status == "queued",
        models.NodeCommand.transport == "daemon").order_by(models.NodeCommand.id)).scalars().first()
    if cmd is None:
        db.commit()
        return None
    cmd.status = "leased"
    cmd.lease_until = utc_now() + LEASE + timedelta(seconds=cmd.timeout_s)
    db.commit()
    return {"id": cmd.id, "argv": cmd.argv, "timeout_s": cmd.timeout_s, "risk": cmd.risk, "digest": cmd.digest}


def report(db, node: models.Node, command_id: int, exit_code, stdout: str, stderr: str,
           status: str | None = None) -> bool:
    cmd = db.get(models.NodeCommand, int(command_id))
    if cmd is None or cmd.node_id != node.id:
        raise NodeError("Comando desconhecido.")
    if cmd.status in ("done", "failed", "timeout"):
        return True  # idempotente
    if cmd.status != "leased" or (cmd.lease_until and utc_now() > cmd.lease_until):
        raise NodeError("Lease expirado.")
    finish(db, cmd, exit_code, stdout, stderr, status)
    node.last_seen = utc_now()
    db.commit()
    return True


def finish(db, cmd: models.NodeCommand, exit_code, stdout: str, stderr: str, status: str | None = None) -> None:
    cmd.exit_code = int(exit_code) if isinstance(exit_code, int) else None
    cmd.stdout = command_policy.redact(stdout or "", MAX_OUTPUT)
    cmd.stderr = command_policy.redact(stderr or "", MAX_OUTPUT)
    if status in ("timeout", "failed", "done"):
        cmd.status = status
    else:
        cmd.status = "done" if cmd.exit_code == 0 else "failed"
    cmd.finished_at = utc_now()
    db.commit()
    _audit("node.result", node=cmd.node_id, command=cmd.id, status=cmd.status)


def result(db, command_id: int) -> dict | None:
    cmd = db.get(models.NodeCommand, int(command_id))
    if cmd is None:
        return None
    return {"id": cmd.id, "node": cmd.node_id, "argv": cmd.argv, "risk": cmd.risk, "transport": cmd.transport,
            "status": cmd.status, "exit_code": cmd.exit_code, "stdout": cmd.stdout or "",
            "stderr": cmd.stderr or ""}
