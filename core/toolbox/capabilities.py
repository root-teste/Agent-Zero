"""Registo de capacidades: o que cada componente faz, o que pode tocar e se está disponível.

Regras: destinos só locais (loopback); escrita nunca é direta (passa por aprovação); nenhum endereço
ou segredo sai nas respostas. Componentes ainda não ativados aparecem como 'nao_ativado'.
"""
import ipaddress
import socket
from dataclasses import dataclass
from urllib.parse import urlsplit

import requests

from ..config import settings


@dataclass(frozen=True)
class Capability:
    id: str
    title: str
    component: str
    can_read: bool
    can_write: bool
    fallback: tuple


REGISTRY = (
    Capability("model.general", "Modelo geral (conversa privada)", "ollama", True, False, ("retry", "report")),
    Capability("model.lab", "Modelo de laboratório (isolado)", "ollama", True, False, ("retry", "report")),
    Capability("tools.read", "Consultas locais de leitura", "nucleo", True, False, ("do_itself",)),
    Capability("actions.write", "Ações de escrita (com aprovação)", "nucleo", False, True, ("report",)),
    Capability("worker.wsl", "Worker de execução (WSL, isolado)", "worker", False, False, ("report",)),
)

NOT_ENABLED = {"worker.wsl"}
MODEL_TIMEOUT_SECONDS = 2


def _loopback_endpoint() -> str | None:
    address = urlsplit(settings.OLLAMA_URL)
    try:
        if address.scheme == "http" and ipaddress.ip_address(address.hostname).is_loopback:
            return settings.OLLAMA_URL.rstrip("/")
    except (ValueError, TypeError):
        return None
    return None


def _ollama_status() -> dict:
    """Estado do modelo local, sem devolver endereços nem erros internos."""
    if not settings.LOCAL_MODEL_ENABLED:
        return {"status": "desativado"}
    endpoint = _loopback_endpoint()
    if endpoint is None:
        return {"status": "configuracao_invalida"}
    try:
        with requests.Session() as session:
            session.trust_env = False
            response = session.get(endpoint + "/api/tags", timeout=MODEL_TIMEOUT_SECONDS, allow_redirects=False)
        if response.status_code != 200:
            return {"status": "indisponivel"}
        names = {item.get("name") for item in response.json().get("models", [])}
        return {"status": "ok", "geral": settings.OLLAMA_MODEL in names,
                "laboratorio": settings.OLLAMA_LAB_MODEL in names}
    except (requests.RequestException, ValueError):
        return {"status": "indisponivel"}


def status() -> list:
    model_state = _ollama_status()
    result = []
    for item in REGISTRY:
        if item.id in NOT_ENABLED:
            state = {"status": "nao_ativado"}
        elif item.id == "model.general":
            state = {"status": model_state["status"], "modelo_disponivel": model_state.get("geral", False)}
        elif item.id == "model.lab":
            state = {"status": model_state["status"], "modelo_disponivel": model_state.get("laboratorio", False)}
        else:
            state = {"status": "ok"}
        result.append({"id": item.id, "title": item.title, "component": item.component,
                       "can_read": item.can_read, "can_write": item.can_write,
                       "fallback": list(item.fallback), **state})
    return result


def tcp_open(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=1):
            return True
    except OSError:
        return False
