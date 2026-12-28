"""Consulta fixa e de leitura da Wazuh por acesso SSH/QGA já configurado."""
from datetime import datetime, timezone
import ipaddress
import json
import re
import subprocess
import threading

from . import wazuh_api
from ..config import settings


class WazuhUnavailable(Exception):
    pass


_lock = threading.Lock()
CORE_COMPONENTS = {"wazuh-remoted", "wazuh-analysisd", "wazuh-db", "wazuh-modulesd", "wazuh-apid", "wazuh-logcollector", "wazuh-syscheckd"}


def configuration():
    if not settings.WAZUH_ENABLED:
        raise WazuhUnavailable("A consulta em tempo real da Wazuh ainda não está configurada.")
    if not settings.WAZUH_LEGACY_SSH_ENABLED:
        raise WazuhUnavailable("A consulta à Wazuh requer a API de leitura; o acesso SSH antigo está desligado.")
    target = settings.WAZUH_SSH_TARGET
    try:
        user, host = target.split("@")
        address = ipaddress.ip_address(host)
        if not re.fullmatch(r"[a-z_][a-z0-9_-]{0,31}", user) or not address.is_private or address.is_unspecified or address.is_multicast:
            raise ValueError()
        if not re.fullmatch(r"[1-9][0-9]{0,8}", settings.WAZUH_VM_ID):
            raise ValueError()
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,100}", settings.WAZUH_CONTAINER):
            raise ValueError()
    except (ValueError, TypeError, AttributeError):
        raise WazuhUnavailable("Configuração de leitura Wazuh inválida; verifique o destino no servidor.") from None
    return target, settings.WAZUH_VM_ID, settings.WAZUH_CONTAINER


def query(operation):
    target, vm, container = configuration()
    allowed = {
        "agents": ["/var/ossec/bin/agent_control", "-l"],
        "manager": ["/var/ossec/bin/wazuh-control", "status"],
    }
    if operation not in allowed:
        raise WazuhUnavailable("Consulta Wazuh não permitida")
    command = ["ssh", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes", "-o", "ConnectTimeout=8",
               "--", target, "qm", "guest", "exec", vm, "--", "docker", "exec", container, *allowed[operation]]
    try:
        result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", timeout=15, shell=False)
        if result.returncode != 0 or len(result.stdout.encode()) > 128_000:
            raise ValueError()
        data = json.loads(result.stdout)
        allowed_exitcodes = (0, 1) if operation == "manager" else (0,)
        if not data.get("exited") or data.get("exitcode") not in allowed_exitcodes or data.get("out-truncated"):
            raise ValueError()
        output = data.get("out-data")
        if not isinstance(output, str) or len(output) > 64_000:
            raise ValueError()
        return output
    except (OSError, ValueError, subprocess.TimeoutExpired):
        raise WazuhUnavailable("Não foi possível obter uma leitura atual da Wazuh por SSH/QGA. Nenhum estado foi presumido.") from None


def parse_agents(text):
    agents = []
    for line in text.splitlines():
        if not line.strip().startswith("ID:"):
            continue
        row = re.fullmatch(r"\s*ID:\s*(\d{3,6}),\s*Name:\s*(.+),\s*IP:\s*([^,]+),\s*(.+)\s*", line)
        if not row:
            raise WazuhUnavailable("Formato de agentes Wazuh não reconhecido; não interpretar como saudável.")
        agent_id, name, _, state = row.groups()
        name = re.sub(r"[^\w .()-]", "?", name)[:120]
        state = state.strip().lower()
        status = {"active": "active", "active/local": "active_local", "disconnected": "disconnected",
                  "never connected": "never_connected", "pending": "pending"}.get(state, "unknown")
        agents.append({"id": agent_id, "name": name, "status": status})
    if not agents or len(agents) > 500:
        raise WazuhUnavailable("Lista de agentes vazia, incompatível ou demasiado grande; estado indisponível.")
    if len({item["id"] for item in agents}) != len(agents):
        raise WazuhUnavailable("Lista de agentes inconsistente")
    return agents


def parse_manager(text):
    states = {}
    for line in text.splitlines():
        row = re.fullmatch(r"(wazuh-[a-z0-9-]+) (is running|not running)\.\.\.", line.strip())
        if row:
            states[row[1]] = row[2] == "is running"
    if not CORE_COMPONENTS.issubset(states):
        raise WazuhUnavailable("Não foi possível confirmar os componentes principais da Wazuh.")
    return {"core_running": all(states[name] for name in CORE_COMPONENTS),
            "core_not_running": sorted(name for name in CORE_COMPONENTS if not states[name]),
            "other_not_running": sorted(name for name, active in states.items() if not active and name not in CORE_COMPONENTS)}


def snapshot():
    if settings.WAZUH_ENABLED and wazuh_api.configured():
        try:
            return wazuh_api.snapshot()
        except wazuh_api.WazuhApiUnavailable as exc:
            raise WazuhUnavailable(str(exc)) from None
    configuration()
    if not _lock.acquire(blocking=False):
        raise WazuhUnavailable("Já existe uma consulta Wazuh em curso. Tente novamente dentro de alguns segundos.")
    try:
        started = datetime.now(timezone.utc).isoformat()
        agents = parse_agents(query("agents"))
        manager = parse_manager(query("manager"))
        endpoints = [item for item in agents if item["id"] != "000"]
        counts = {state: sum(item["status"] == state for item in endpoints)
                  for state in ("active", "disconnected", "never_connected", "pending", "unknown")}
        return {"available": True, "source": "Wazuh manager CLI via SSH/QGA", "classification": "internal",
                "external_delegation": False, "collection_started_at": started,
                "observed_at": datetime.now(timezone.utc).isoformat(), "agents": endpoints,
                "agent_counts": counts, "manager": manager,
                "alerts_evaluated": False, "vulnerabilities_evaluated": False}
    finally:
        _lock.release()


def wants_status(text):
    import unicodedata
    normalized = "".join(c for c in unicodedata.normalize("NFD", text.lower()) if unicodedata.category(c) != "Mn")
    return bool(re.search(r"\bwazuh\b", normalized) and re.search(r"estado|status|sistema|saude|agentes|conectad|monitor", normalized))


def answer(snapshot):
    counts = snapshot["agent_counts"]
    lines = [f"Consulta atual da Wazuh em {snapshot['observed_at']} (UTC).",
             f"Agentes monitorizados: {counts['active']} ativos, {counts['disconnected']} desligados, "
             f"{counts['never_connected']} nunca ligados, {counts['pending']} pendentes e {counts['unknown']} com estado desconhecido."]
    labels = {"active": "ativo", "disconnected": "desligado", "never_connected": "nunca ligado", "pending": "pendente", "unknown": "desconhecido"}
    for item in snapshot["agents"]:
        lines.append(f"- {item['name']} (ID {item['id']}): {labels[item['status']]}")
    lines.append("Os componentes principais do gestor Wazuh estão em execução." if snapshot["manager"]["core_running"]
                 else "Componentes principais sem execução: " + ", ".join(snapshot["manager"]["core_not_running"]))
    lines.append("Um agente desligado representa uma lacuna de monitorização; não prova que o computador esteja desligado ou comprometido.")
    lines.append("Esta consulta não analisou alertas, vulnerabilidades ou o indexador. Agentes ativos não significam ausência de ameaças. Nenhum serviço foi alterado.")
    return "\n".join(lines)
