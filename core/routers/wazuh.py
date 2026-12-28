"""Wazuh: estado e agentes (leitura) para o painel. Sem credenciais, tokens ou endereços internos."""
from fastapi import APIRouter, HTTPException, Request

from ..recon import wazuh
from ..recon import incident_triage
from ..config import settings
from ..guard.rate_limiter import require_general_rate

router = APIRouter(prefix="/wazuh", tags=["wazuh"])


@router.get("/triage")
def triage(request: Request):
    require_general_rate(request)
    return incident_triage.collect()


@router.get("/config")
def wazuh_config(request: Request):
    require_general_rate(request)
    return {"enabled": settings.WAZUH_ENABLED, "api_configured": bool(
        settings.WAZUH_API_URL and settings.WAZUH_API_USER and settings.WAZUH_API_PASSWORD),
        "dashboard_url": settings.WAZUH_DASHBOARD_URL or None, "classification": "internal",
        "external_delegation": False}


@router.get("/status")
def wazuh_status(request: Request):
    require_general_rate(request)
    try:
        return wazuh.snapshot()
    except wazuh.WazuhUnavailable:
        raise HTTPException(503, "Consulta Wazuh indisponível.") from None
