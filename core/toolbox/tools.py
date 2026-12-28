"""Catálogo fechado: apenas handlers revistos podem executar pelo núcleo."""
from datetime import datetime, timezone
import os
from pathlib import Path
import platform
import shutil
import sys
import time

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.engine import make_url

from ..config import settings
from ..recon import wazuh
from ..lab import network_tools
from ..lab import infra_tools
from ..lab import logs_tools
from ..llm import ai_tools
from ..recon import security_tools
from ..integrations import automation_tools
from ..brain import learn_tools
from ..integrations import comm_tools
from ..recon import pentest_tools
from ..lab import homelab_tools

# Início do processo para cálculo de uptime.
_PROCESS_START = time.monotonic()
_PROCESS_START_DT = datetime.now(timezone.utc)


class NoArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SummaryArguments(NoArguments):
    text: str = Field(min_length=1, max_length=12000)
    max_tokens: int = Field(default=200, ge=32, le=1000, strict=True)


class RecommendationArguments(NoArguments):
    context: str = Field(min_length=1, max_length=3000)
    limit: int = Field(default=5, ge=1, le=20, strict=True)


class FlashcardArguments(NoArguments):
    topic: str = Field(min_length=1, max_length=1000)
    count: int = Field(default=10, ge=1, le=20, strict=True)


class NoteArguments(NoArguments):
    query: str = Field(min_length=1, max_length=1000)
    limit: int = Field(default=5, ge=1, le=10, strict=True)


class ReportArguments(NoArguments):
    xml: str = Field(min_length=1, max_length=20000)


def system_snapshot():
    return {"os": platform.system(), "architecture": platform.machine(),
            "python": platform.python_version(), "logical_cpus": os.cpu_count()}


def storage_snapshot():
    url = make_url(settings.DATABASE_URL)
    if url.get_backend_name() != "sqlite" or not url.database or url.database == ":memory:":
        return {"scope": "application_data", "available": False}
    target = Path(url.database).resolve().parent
    usage = shutil.disk_usage(target)
    return {"scope": "application_data", "available": True, "total_bytes": usage.total,
            "used_bytes": usage.used, "free_bytes": usage.free}


def memory_status():
    if not settings.SECOND_BRAIN_ROOT:
        return {"configured": False, "index_available": False}
    base = Path(settings.SECOND_BRAIN_ROOT).resolve()
    path = (base / "90-Config/memoria.sqlite").resolve()
    available = path.is_relative_to(base) and path.is_file()
    if not available:
        return {"configured": True, "index_available": False}
    info = path.stat()
    return {"configured": True, "index_available": True, "size_bytes": info.st_size,
            "modified_at": datetime.fromtimestamp(info.st_mtime, timezone.utc).isoformat()}


def process_status():
    """Estado do processo atual: memória residente e tempo de atividade."""
    try:
        import resource
        rss_bytes = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024
    except (ImportError, AttributeError):
        rss_bytes = None
    uptime = time.monotonic() - _PROCESS_START
    return {
        "python": sys.version.split()[0],
        "platform": sys.platform,
        "pid": os.getpid(),
        "rss_bytes": rss_bytes,
        "uptime_seconds": round(uptime, 2),
        "started_at": _PROCESS_START_DT.isoformat(),
    }


def network_status():
    """Estado da API local — apenas portas configuradas, sem varredura de rede."""
    api_url = settings.API_URL
    return {
        "api_url": api_url,
        "loopback_only": api_url.startswith("http://127.0.0.1") or api_url.startswith("http://localhost"),
        "local_model_enabled": settings.LOCAL_MODEL_ENABLED,
        "local_model_endpoint": settings.OLLAMA_URL if settings.LOCAL_MODEL_ENABLED else None,
        "wazuh_enabled": settings.WAZUH_ENABLED,
        "public_delegation_enabled": settings.PUBLIC_DELEGATION_ENABLED,
        "script_execution_enabled": settings.EXECUTION_ENABLED,
        "scheduler_enabled": settings.SCHEDULER_ENABLED,
    }


def time_status():
    """Hora atual em UTC e estado do relógio do servidor."""
    return {
        "utc": datetime.now(timezone.utc).isoformat(),
        "local_timezone": datetime.now().astimezone().tzname(),
        "uptime_seconds": round(time.monotonic() - _PROCESS_START, 2),
    }


def config_status():
    """Configuração visível sem segredos: apenas flags on/off e metadados."""
    return {
        "script_execution_enabled": settings.EXECUTION_ENABLED,
        "scheduler_enabled": settings.SCHEDULER_ENABLED,
        "local_model_enabled": settings.LOCAL_MODEL_ENABLED,
        "ollama_model": settings.OLLAMA_MODEL if settings.LOCAL_MODEL_ENABLED else None,
        "ollama_lab_model": settings.OLLAMA_LAB_MODEL if settings.LOCAL_MODEL_ENABLED else None,
        "public_delegation_enabled": settings.PUBLIC_DELEGATION_ENABLED,
        "wazuh_enabled": settings.WAZUH_ENABLED,
        "second_brain_configured": bool(settings.SECOND_BRAIN_ROOT),
        "api_key_configured": bool(settings.API_KEY and len(settings.API_KEY) >= 32),
        "database_backend": make_url(settings.DATABASE_URL).get_backend_name(),
    }


def backup_status():
    """Lista de backups disponíveis sem conteúdo nem caminhos internos."""
    from ..ops import backup
    items = backup.list_backups()
    return {"available": len(items), "backups": items[:20]}


def create_backup():
    """Cria um backup manual do banco local."""
    from ..ops import backup
    return backup.create_backup()


REGISTRY = {
    "system.snapshot": ("Estado básico do computador", system_snapshot),
    "storage.snapshot": ("Espaço no disco dos dados da aplicação", storage_snapshot),
    "memory.status": ("Disponibilidade do índice do segundo cérebro", memory_status),
    "process.status": ("Estado do processo atual (memória e atividade)", process_status),
    "network.status": ("Configuração de rede da API local", network_status),
    "time.status": ("Hora atual e tempo de atividade", time_status),
    "config.status": ("Configuração visível sem segredos", config_status),
    "backup.status": ("Backups disponíveis do banco local", backup_status),
    "backup.create": ("Criar backup manual do banco local", create_backup),
    # Fase 1 tools
    "network.hosts": ("Lista de hosts ativos na rede local", network_tools.network_hosts),
    "infra.containers": ("Lista de containers Docker em todos os hosts", infra_tools.infra_containers),
    "infra.services": ("Estado dos serviços systemd", infra_tools.infra_services),
    "infra.resources": ("Uso de recursos (CPU, RAM, disco)", infra_tools.infra_resources),
    "logs.errors": ("Erros críticos das últimas 6 horas", logs_tools.logs_errors),
    "logs.recent": ("Logs recentes do sistema", logs_tools.logs_recent),
    "ai.models": ("Modelos de IA disponíveis (Ollama + 9Router)", ai_tools.ai_models),
    "ai.metrics": ("Métricas de uso de IA", ai_tools.ai_metrics),
    "ai.queue": ("Estado da fila de processamento de IA", ai_tools.ai_queue),
    # Fase 2 tools
    "security.certificates": ("Validade de certificados TLS/SSL", security_tools.security_certificates),
    "security.audit": ("Auditoria de segurança básica", security_tools.security_audit),
    "automation.n8n": ("Estado do n8n (workflows e execuções)", automation_tools.automation_n8n),
    "automation.tasks": ("Tarefas agendadas (cron, systemd, Agent Zero)", automation_tools.automation_tasks),
    "automation.scripts": ("Scripts de automação disponíveis", automation_tools.automation_scripts),
    "learn.notes": ("Buscar notas no segundo cérebro (Obsidian)", learn_tools.learn_notes),
    "learn.summarize": ("Resumir texto longo", learn_tools.learn_summarize),
    "learn.recommend": ("Recomendar notas relacionadas", learn_tools.learn_recommend),
    "learn.flashcards": ("Gerar flashcards para estudo", learn_tools.learn_flashcards),
    "comm.notifications": ("Enviar notificações (Telegram, Discord)", comm_tools.comm_notifications),
    "comm.messages": ("Mensagens recentes (Chatwoot, WhatsApp)", comm_tools.comm_messages),
    "comm.whatsapp": ("Estado das instâncias WhatsApp", comm_tools.comm_whatsapp),
    # Fase 3 tools - Pentest
    "pentest.scan": ("Scan de vulnerabilidades (nmap)", pentest_tools.pentest_scan),
    "pentest.report": ("Gerar relatório de pentest", pentest_tools.pentest_report),
    "pentest.wordlists": ("Wordlists disponíveis para pentest", pentest_tools.pentest_wordlists),
    "pentest.port_check": ("Verificação de portas em alvos autorizados", pentest_tools.pentest_port_check),
    # Fase 4 - Homelab Integration
    "homelab.overview": ("Visão geral de todos os serviços do homelab", homelab_tools.homelab_overview),
    "homelab.nextcloud": ("Estatísticas do Nextcloud", homelab_tools.homelab_nextcloud_stats),
    "homelab.firefly": ("Estatísticas do Firefly III", homelab_tools.homelab_firefly_stats),
    "homelab.mealie": ("Estatísticas do Mealie", homelab_tools.homelab_mealie_stats),
    "homelab.grafana": ("Estatísticas do Grafana", homelab_tools.homelab_grafana_stats),
    "homelab.prometheus": ("Estatísticas do Prometheus", homelab_tools.homelab_prometheus_stats),
    "homelab.adguard": ("Estatísticas do AdGuard Home", homelab_tools.homelab_adguard_stats),
    "homelab.immich": ("Estatísticas do Immich", homelab_tools.homelab_immich_stats),
    "homelab.wazuh": ("Estatísticas do Wazuh", homelab_tools.homelab_wazuh_stats),
    "homelab.vaultwarden": ("Estatísticas do Vaultwarden", homelab_tools.homelab_vaultwarden_stats),
    "homelab.navidrome": ("Estatísticas do Navidrome", homelab_tools.homelab_navidrome_stats),
    "homelab.metube": ("Estatísticas do MeTube", homelab_tools.homelab_metube_stats),
    "homelab.chatwoot": ("Estatísticas do Chatwoot", homelab_tools.homelab_chatwoot_stats),
    "homelab.evolution": ("Estatísticas do Evolution API", homelab_tools.homelab_evolution_stats),
    "homelab.npm": ("Estatísticas do Nginx Proxy Manager", homelab_tools.homelab_npm_stats),
}


def available_registry():
    base = {**REGISTRY}
    if settings.WAZUH_ENABLED:
        base["wazuh.status"] = ("Estado atual da Wazuh (leitura)", wazuh.snapshot)
        from ..recon.incident_triage import collect
        base["wazuh.triage"] = ("Triagem de incidentes de monitorização Wazuh (só leitura)", collect)
    return base


WRITE_TOOLS = {"backup.create"}
AGENT_READ_TOOLS = ("system.snapshot", "storage.snapshot", "memory.status", "process.status",
                    "network.status", "time.status", "config.status", "backup.status",
                    "wazuh.status", "wazuh.triage")
REVIEWED_TOOLS = frozenset(AGENT_READ_TOOLS) | WRITE_TOOLS
ARGUMENT_MODELS = {"learn.summarize": SummaryArguments, "learn.recommend": RecommendationArguments,
                   "learn.flashcards": FlashcardArguments, "learn.notes": NoteArguments,
                   "pentest.report": ReportArguments}

# Override the old handlers; only these adapters have the reviewed contracts.
from .reviewed_tools import ADAPTERS
from ..lab import service_monitors
for _tool_id, _handler in ADAPTERS.items():
    REGISTRY[_tool_id] = (REGISTRY[_tool_id][0], _handler)
for _tool_id, _handler in service_monitors.ADAPTERS.items():
    REGISTRY[_tool_id] = ("Configuração dos monitores privados" if _tool_id == "homelab.overview" else
                         "Disponibilidade HTTP de " + service_monitors.TOOLS[_tool_id] + " (sem estatísticas)", _handler)
for _tool_id, _title in {
    "network.hosts": "Contagem da cache local de vizinhos (não prova hosts ativos)",
    "infra.containers": "Estados dos contentores do Docker local",
    "logs.errors": "Contagem limitada de erros do sistema local",
    "logs.recent": "Contagem limitada de eventos locais, sem mensagens brutas",
    "ai.models": "Disponibilidade dos modelos no Ollama local",
    "ai.metrics": "Consumo de inferência registado localmente",
    "ai.queue": "Estados dos objetivos locais (não é fila global de GPU)",
    "security.audit": "Verificação da política da aplicação (não audita todo o computador)",
    "security.certificates": "Validade da CA configurada (não testa TLS remoto)",
    "automation.tasks": "Estados das agendas do Agente Zero",
    "automation.scripts": "Metadados dos launchers da aplicação, sem execução",
    "pentest.report": "Resumo de XML Nmap fornecido, sem executar varredura",
    "pentest.wordlists": "Metadados limitados de listas locais, sem ler conteúdo",
    "homelab.immich": "Contagem das evidências de fotos autorizadas já importadas",
    "homelab.wazuh": "Triagem pelo conector Wazuh de leitura existente",
}.items():
    REGISTRY[_tool_id] = (_title, REGISTRY[_tool_id][1])
REVIEWED_TOOLS = REVIEWED_TOOLS | frozenset(ADAPTERS)
REVIEWED_TOOLS = REVIEWED_TOOLS | frozenset(service_monitors.ADAPTERS)
AGENT_READ_TOOLS = (*AGENT_READ_TOOLS, *(key for key in ADAPTERS if key not in ARGUMENT_MODELS))
AGENT_READ_TOOLS = (*AGENT_READ_TOOLS, *service_monitors.ADAPTERS)

BLOCK_REASONS = {
    "comm.notifications": "Envio exige canal, destinatário, conteúdo e aprovação específicos; não implementado.",
    "comm.messages": "Falta separar conta pessoal/empresarial e aprovar o escopo de leitura das conversas.",
    "comm.whatsapp": "Falta conta de leitura e escopo explícito por instância pessoal/empresarial.",
    "pentest.scan": "Varredura ativa exige alvo, escopo e aprovação; não é consulta passiva.",
    "pentest.port_check": "Sondagem ativa: só por rota dedicada, com alvo dentro do escopo autorizado e confirmação.",
    "automation.n8n": "Faltam conexão TLS configurada e conta somente de leitura com escopo definido.",
}


def metadata(tool_id):
    effect = ("write" if tool_id in WRITE_TOOLS else "communication" if tool_id == "comm.notifications"
              else "active_network" if tool_id in {"pentest.scan", "pentest.port_check"}
              else "passive_read")
    configured_monitor = tool_id not in service_monitors.TOOLS or service_monitors.status()[service_monitors.TOOLS[tool_id]]["configured"]
    available = tool_id in REVIEWED_TOOLS and configured_monitor
    return {"effect": effect, "read_only": effect == "passive_read",
            "uses_local_model": tool_id in {"learn.summarize", "learn.flashcards"},
            "requires_arguments": tool_id in ARGUMENT_MODELS,
            "available": available,
            "requires_approval": effect != "passive_read",
            "unavailable_reason": None if available else "Configure a origem e CA em Integrações → Conexões; consulta só cabeçalhos HTTP, sem credenciais ou estatísticas." if tool_id in service_monitors.TOOLS else BLOCK_REASONS.get(tool_id, "Faltam conector configurado, TLS e permissões de leitura verificadas; o handler legado não é executado.")}


def catalog():
    return [{"id": key, "title": value[0], "version": "1.0", **metadata(key),
             "classification": "internal", "external_delegation": False,
             "arguments_schema": ARGUMENT_MODELS.get(key, NoArguments).model_json_schema()}
            for key, value in available_registry().items()]


def run(tool_id, arguments):
    registry = available_registry()
    if tool_id not in registry:
        raise KeyError(tool_id)
    policy = metadata(tool_id)
    if not policy["available"]:
        # Não executar handlers legados nem inferência/rede como alternativa.
        if arguments:
            ARGUMENT_MODELS.get(tool_id, NoArguments).model_validate(arguments)
        return {"tool_id": tool_id, "version": "1.0", "classification": "internal",
                "read_only": policy["read_only"], "effect": policy["effect"],
                "external_delegation": False, "result": {"available": False, "error": policy["unavailable_reason"]},
                "observed_at": datetime.now(timezone.utc).isoformat()}
    validated = ARGUMENT_MODELS.get(tool_id, NoArguments).model_validate(arguments)
    try:
        result = registry[tool_id][1](**validated.model_dump())
    except wazuh.WazuhUnavailable:
        result = {"available": False, "error": "Consulta indisponível"}
    except (OSError, ValueError):
        # Não devolver paths ou conteúdo de exceções do sistema.
        result = {"available": False, "error": "Consulta local indisponível"}
    return {"tool_id": tool_id, "version": "1.0", "classification": "internal",
            "read_only": tool_id not in WRITE_TOOLS, "external_delegation": False, "result": result,
            "observed_at": datetime.now(timezone.utc).isoformat()}


class PlanRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tools: list[str] = Field(min_length=1, max_length=5)


def plan(request):
    selected = list(dict.fromkeys(request.tools))
    unknown = [item for item in selected if item not in available_registry() or item not in AGENT_READ_TOOLS or not metadata(item)["available"]]
    if unknown:
        return {"status": "needs_capability", "steps": [], "executed": False,
                "reason": "Há capacidades indisponíveis. Nenhum comando alternativo será executado.",
                "external_delegation": False}
    return {"status": "ready", "steps": [{"tool_id": item, "arguments": {}} for item in selected],
            "budget": {"max_local_calls": len(selected), "max_external_calls": 0},
            "executed": False, "external_delegation": False}
