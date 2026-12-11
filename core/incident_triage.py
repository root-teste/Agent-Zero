"""Triagem determinística de monitorização. Não diagnostica compromisso nem executa remediação."""
import re
from datetime import datetime, timezone

from . import wazuh

STATES = ("active", "disconnected", "never_connected", "pending", "unknown")
MAX_FINDINGS = 10


def unavailable():
    return {"available": False, "status": "unknown", "classification": "internal",
            "external_delegation": False, "executed_actions": [], "findings": [],
            "reason": "Não há evidência atual e válida suficiente para fazer a triagem.",
            "next_checks": ["Configurar e validar o conector Wazuh de leitura."]}


def assess(snapshot, now=None):
    """Avalia apenas a amostra recebida; contagens globais não provam cobertura completa."""
    now = now or datetime.now(timezone.utc)
    try:
        if snapshot.get("available") is not True:
            return unavailable()
        observed = datetime.fromisoformat(snapshot["observed_at"])
        if observed.tzinfo is None or not -30 <= (now - observed).total_seconds() <= 300:
            return unavailable()
        agents, manager = snapshot["agents"], snapshot["manager"]
        if not isinstance(agents, list) or len(agents) > 500 or type(manager["core_running"]) is not bool:
            return unavailable()
        missing = manager["core_not_running"]
        if (not isinstance(missing, list) or len(missing) > 30
                or any(name not in wazuh.CORE_COMPONENTS for name in missing)
                or manager["core_running"] != (not missing)):
            return unavailable()
        counts = dict.fromkeys(STATES, 0)
        seen, findings = set(), []
        if missing:
            findings.append({"code": "manager_component_missing", "priority": "high",
                             "evidence": {"components": sorted(set(missing))},
                             "interpretation": "Há componentes principais do gestor sem execução confirmada.",
                             "next_check": "Verificar o serviço e os logs do gestor por conector de leitura."})
        for agent in agents:
            agent_id, state = agent["id"], agent["status"]
            if not isinstance(agent_id, str) or not re.fullmatch(r"\d{3,6}", agent_id) or agent_id in seen or state not in STATES:
                return unavailable()
            seen.add(agent_id)
            if agent_id == "000":
                continue
            counts[state] += 1
            if state != "active":
                findings.append({"code": "agent_" + state, "priority": "medium" if state == "disconnected" else "review",
                                 "evidence": {"agent_id": agent_id, "status": state},
                                 "interpretation": "A cobertura de monitorização deste agente requer verificação.",
                                 "next_check": "Verificar último contacto, conectividade e estado do serviço por leitura."})
        return {"available": True, "status": "attention" if findings else "no_findings_in_observed_scope" if sum(counts.values()) else "unknown",
                "classification": "internal", "external_delegation": False,
                "observed_at": observed.astimezone(timezone.utc).isoformat(),
                "source": "wazuh.snapshot", "counts_in_observed_scope": counts,
                "inventory_completeness": "not_confirmed", "findings": findings[:MAX_FINDINGS],
                "finding_count": len(findings), "findings_truncated": len(findings) > MAX_FINDINGS,
                "executed_actions": [], "alerts_evaluated": False, "vulnerabilities_evaluated": False,
                "limitations": ["Agente desligado não prova computador desligado ou comprometido.",
                                "Agente ativo não prova ausência de ameaças.",
                                "A triagem não confirma a integridade nem a totalidade do inventário."],
                "next_checks": ["Recolher diagnóstico de leitura no escopo do incidente antes de propor alterações."]}
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
        return unavailable()


def collect():
    try:
        return assess(wazuh.snapshot())
    except wazuh.WazuhUnavailable:
        return unavailable()
