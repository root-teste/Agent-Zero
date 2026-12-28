"""Diagnóstico: cada peça do Agente Zero está no ar? Só leitura, respostas em segundos."""
from __future__ import annotations

import json
import os
import shutil

import requests
from sqlalchemy import func, select

from .. import database, models, sentinel
from ..lab import lab_keys, nodes
from ..config import settings
from ..runtime_paths import data_directory


def _script(name: str) -> str:
    """Dica de script conforme o sistema: .\\scripts\\windows\\Iniciar-X.ps1 no Windows, ./scripts/linux/iniciar-x.sh no Linux."""
    return f".\\scripts\\windows\\{name}.ps1" if os.name == "nt" else f"./scripts/linux/{name.lower()}.sh"


def _http(url: str, timeout: float = 2.5) -> int | None:
    try:
        with requests.Session() as s:
            s.trust_env = False
            return s.get(url, timeout=timeout, allow_redirects=False).status_code
    except requests.RequestException:
        return None


def _port(port: int, host: str = "127.0.0.1") -> bool:
    import socket
    try:
        with socket.create_connection((host, int(port)), timeout=1.5):
            return True
    except OSError:
        return False


def run() -> dict:
    checks = []

    def add(name: str, ok: bool, detail: str, fix: str = "", needed: bool = True) -> None:
        checks.append({"name": name, "ok": bool(ok), "detail": detail, "fix": "" if ok else fix, "needed": needed})

    # Modelo local
    models_ok, detail = False, "Ollama não responde"
    try:
        with requests.Session() as s:
            s.trust_env = False
            tags = s.get(settings.OLLAMA_URL.rstrip("/") + "/api/tags", timeout=3).json()
        names = [m.get("name") for m in tags.get("models", [])]
        models_ok = settings.OLLAMA_MODEL in names
        detail = f"{settings.OLLAMA_MODEL} " + ("instalado" if models_ok else "NÃO instalado") + \
            f"; contexto {settings.OLLAMA_NUM_CTX}"
    except (requests.RequestException, ValueError):
        pass
    add("Modelo local (Ollama)", models_ok, detail, "abra o Ollama ou rode: ollama serve")

    port = os.getenv("MCP_PORT", "8077")
    add("Servidor MCP (Paperclip → agente)", _port(port), f"porta {port}", _script("Iniciar-MCP"))
    hub_port = os.getenv("NODE_HUB_PORT", "8078")
    add("Node Hub (daemons dos aparelhos)", _http(f"http://127.0.0.1:{hub_port}/health") == 200,
        f"porta {hub_port}", _script("Iniciar-NodeHub"), needed=False)
    beat = sentinel.alive()
    add("Sentinela (arquivos e lab)", bool(beat),
        f"pid {beat['pid']}, lab {'ligado' if beat.get('lab') else 'desligado'}" if beat else "parado",
        "/vigiar no az chat ou " + _script("Iniciar-Sentinela"), needed=False)

    paperclip = os.getenv("PAPERCLIP_URL", "http://10.20.0.109:3100")
    add("Paperclip", _http(paperclip) is not None, paperclip, "confira o container no .109", needed=False)
    router = os.getenv("NINEROUTER_URL", "http://10.20.0.90:20128")
    add("9Router (modo nuvem)", _http(router) is not None, router, "confira o serviço no .90", needed=False)

    add("ssh no PATH", bool(shutil.which("ssh")), shutil.which("ssh") or "ausente", "instale o cliente OpenSSH")
    add("nmap neste PC", bool(shutil.which("nmap")), shutil.which("nmap") or "ausente",
        "opcional: instale o nmap para pentest.scan local (os servidores já têm)", needed=False)
    for key, purpose in (("NINEROUTER_API_KEY", "/nuvem"), ("PAPERCLIP_API_KEY", "paperclip.* e modo privado")):
        origin = lab_keys.source(key)
        add(f"Chave {key}", bool(origin), f"definida ({origin})" if origin else "não definida",
            f"defina no .env ou rode: python -m core.lab.lab_keys set {key} (habilita {purpose})", needed=False)

    with database.SessionLocal() as db:
        rows = nodes.list_nodes(db)
        reach = [n["id"] for n in rows if n.get("online") or n.get("ssh")]
        items = db.execute(select(func.count(models.KnowledgeItem.id))).scalar() or 0
        unused = db.execute(select(func.count(models.KnowledgeItem.id))
                            .where(models.KnowledgeItem.uses == 0)).scalar() or 0
    add("Aparelhos com rota", bool(reach), f"{len(reach)} de {len(rows)}: {', '.join(reach) or 'nenhum'}",
        "use /inscrever <id> ou NODE_SSH_USERS no .env")
    add("Memória de longo prazo", True, f"{items} itens ({unused} nunca usados)")

    last = None
    try:
        lines = (data_directory() / "eval-history.jsonl").read_text(encoding="utf-8").strip().splitlines()
        last = json.loads(lines[-1]) if lines else None
    except (OSError, ValueError):
        pass
    add("Régua de qualidade", bool(last and last["passed"] >= last["total"] - 1),
        f"{last['passed']}/{last['total']} em {last['when'][:10]}" if last else "nunca rodou",
        "python -m core.session.agent_eval", needed=False)

    broken = [c["name"] for c in checks if not c["ok"] and c["needed"]]
    return {"ok": not broken, "broken": broken,
            "optional_off": [c["name"] for c in checks if not c["ok"] and not c["needed"]], "checks": checks}
