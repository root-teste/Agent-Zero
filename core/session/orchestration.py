"""Local routing policy. No network, private-context export or execution authority."""
from typing import Literal

from pydantic import BaseModel, ConfigDict

from ..config import settings
from .delegation import PublicTask, build_packet, digest


def objective_route(item):
    """Derived private routing metadata; never reclassify a goal as public."""
    decision = route(RouteRequest(kind="private_reasoning"))
    if item.status == "waiting_local_model":
        decision["state"] = "waiting_local_model"
    decision["resume"] = "explicit_request_only"
    decision["classification"] = "private"
    return decision


class RouteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["routine", "private_reasoning", "complex_reasoning"]
    public_task: PublicTask | None = None


def status():
    return {
        "policy": "local_control_public_catalog_only",
        "external_transport_enabled": settings.EXTERNAL_SPECIALIST_ENABLED and settings.PUBLIC_DELEGATION_ENABLED,
        "external_provider_selected": bool(settings.PUBLIC_AGENT_MODEL and settings.PUBLIC_AGENT_URL),
        "automatic_fallback": False,
        "private_export": False,
        "external_budget": {"calls_per_packet": 1, "max_output_tokens": 1200,
                            "financial_ledger_ready": False},
        "paperclip": {"connected": False, "role": "optional_public_task_tracking"},
    }


def route(request: RouteRequest):
    if request.public_task is not None and request.kind != "complex_reasoning":
        raise ValueError("Pacote público só é permitido para análise complexa")
    base = {"executed": False, "automatic_fallback": False, "private_export": False}
    if request.kind == "routine":
        return {**base, "route": "local_tool", "state": "requires_tool_selection",
                "reason": "Usar catálogo local; esta consulta não autoriza nem executa ferramentas."}
    if request.kind == "private_reasoning" or request.public_task is None:
        return {**base, "route": "local_model",
                "state": "local_only" if settings.LOCAL_MODEL_ENABLED else "waiting_local_model",
                "reason": "Disponibilidade configurada não prova saúde do modelo; falhas ficam locais."}
    packet = build_packet(request.public_task)
    return {**base, "route": "external_specialist", "state": "blocked",
            "reason": "Preparar e aprovar pelo canal de delegação; fornecedor e orçamento financeiro pendentes.",
            "packet": packet, "packet_digest": digest(packet)}
