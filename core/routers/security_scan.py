"""Rotas dedicadas para ações ativas e consultas externas. Nunca acessíveis ao modelo.

Cada ação ativa exige confirm=true no próprio pedido, passa pelo escopo e fica auditada.
"""
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from ..recon import osint_shodan, pentest_tools
from ..logging_config import audit
from ..guard.rate_limiter import require_general_rate

router = APIRouter(tags=["security"])


class PortCheckRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    target: str = Field(min_length=1, max_length=253)
    ports: list[int] | None = Field(default=None, max_length=16)
    force: bool = False
    confirm: Literal[True]


@router.post("/security/port-check")
def port_check(request: Request, body: PortCheckRequest):
    require_general_rate(request)
    result = pentest_tools.pentest_port_check(body.target, body.ports, body.force)
    audit.event("security.port_check", resource=f"alvo:{'in-scope' if result.get('available') else 'recusado'}",
                actor="user", status="ok" if result.get("available") else "recusado")
    if not result.get("available"):
        raise HTTPException(422, result.get("error", "Pedido recusado."))
    return result


@router.get("/osint/shodan")
def shodan_lookup(request: Request, ip: str = Query(min_length=3, max_length=45), force: bool = False):
    require_general_rate(request)
    result = osint_shodan.lookup(ip, force)
    audit.event("osint.shodan", resource="endereco-autorizado" if result.get("available") else "recusado",
                actor="user", status="ok" if result.get("available") else "recusado")
    if not result.get("available"):
        raise HTTPException(422, result.get("error", "Consulta recusada."))
    return result
