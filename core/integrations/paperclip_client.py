"""Cliente do Paperclip para a sessão: ver tarefas, criar tarefa para um agente e acordá-lo.

Config (.env, definida pelo operador): PAPERCLIP_URL (padrão http://10.20.0.109:3100),
PAPERCLIP_API_KEY (chave de board/agente; .env ou cofre local via core.lab.lab_keys) e PAPERCLIP_COMPANY_ID (id da empresa no Paperclip; obrigatório).
Escritas (criar tarefa / acordar agente) passam por confirmação na sessão.
"""
from __future__ import annotations

import os

import requests

from ..lab import lab_keys



class PaperclipUnavailable(Exception):
    pass


def _cfg():
    key = lab_keys.get("PAPERCLIP_API_KEY")
    if not key:
        raise PaperclipUnavailable("Defina PAPERCLIP_API_KEY no .env ou no cofre (python -m core.lab.lab_keys set PAPERCLIP_API_KEY).")
    company = os.getenv("PAPERCLIP_COMPANY_ID", "").strip()
    if not company:
        raise PaperclipUnavailable("Defina PAPERCLIP_COMPANY_ID no .env com o id da empresa no Paperclip.")
    return os.getenv("PAPERCLIP_URL", "http://10.20.0.109:3100").rstrip("/"), key, company


def _call(method: str, path: str, body=None):
    base, key, _ = _cfg()
    try:
        with requests.Session() as s:
            s.trust_env = False
            r = s.request(method, base + path, json=body, timeout=(5, 30), allow_redirects=False,
                          headers={"Authorization": f"Bearer {key}", "Accept": "application/json"})
    except requests.RequestException as exc:
        raise PaperclipUnavailable("Paperclip inacessível.") from exc
    if r.status_code >= 400:
        raise PaperclipUnavailable(f"Paperclip respondeu {r.status_code}.")
    try:
        return r.json()
    except ValueError:
        return {}


def agents() -> list[dict]:
    _, _, company = _cfg()
    data = _call("GET", f"/api/companies/{company}/agents")
    arr = data.get("agents", data) if isinstance(data, dict) else data
    return [{"id": a["id"], "name": a["name"], "adapter": a.get("adapterType"), "status": a.get("status")}
            for a in arr or []]


def _agent_id(name_or_id: str) -> str:
    for a in agents():
        if name_or_id in (a["id"], a["name"]) or a["name"].lower() == (name_or_id or "").lower():
            return a["id"]
    raise PaperclipUnavailable("Agente não encontrado no Paperclip.")


def issues(status: str | None = None, limit: int = 20) -> list[dict]:
    _, _, company = _cfg()
    data = _call("GET", f"/api/companies/{company}/issues?limit=200")
    arr = data.get("issues", data.get("items", data)) if isinstance(data, dict) else data
    out = [{"id": i.get("identifier"), "title": i.get("title"), "status": i.get("status")}
           for i in arr or [] if not status or i.get("status") == status]
    return out[:max(1, min(limit, 50))]


def create_issue(title: str, description: str, assignee: str | None = None) -> dict:
    _, _, company = _cfg()
    body = {"title": title[:200], "description": description[:8000]}
    if assignee:
        body["assigneeAgentId"] = _agent_id(assignee)
    data = _call("POST", f"/api/companies/{company}/issues", body)
    return {"created": True, "id": data.get("identifier"), "title": data.get("title")}


def wake(agent: str) -> dict:
    agent_id = _agent_id(agent)
    _call("POST", f"/api/agents/{agent_id}/wakeup", {})
    return {"woken": True, "agent": agent}


def comment(issue: str, body: str) -> dict:
    """Publica um comentário numa tarefa (id ou identificador, ex.: PES-23). O texto vai direto
    do Agente Zero local para o Paperclip (LAN), sem passar por modelo de nuvem."""
    import re
    if not re.fullmatch(r"[A-Za-z0-9-]{1,64}", issue or ""):
        raise PaperclipUnavailable("Identificador de tarefa inválido.")
    _call("POST", f"/api/issues/{issue}/comments", {"body": body[:20_000]})
    return {"commented": True, "issue": issue}
