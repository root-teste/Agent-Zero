"""Inventário de rede para a UI — leitura da memória de rede (network_memory).

Alimenta a aba "Rede" do painel com os ativos próprios e dicas de acesso.
Não escaneia; só lê o inventário carregado (semeado de ativos.json).
"""
from fastapi import APIRouter, Request

from ..lab import network_memory
from ..guard.rate_limiter import require_general_rate

router = APIRouter(prefix="/network", tags=["network"])


@router.get("/inventory")
def inventory(request: Request, estado: str | None = None, categoria: str | None = None):
    require_general_rate(request)
    return network_memory.inventory(estado=estado, categoria=categoria)


@router.get("/route/{host}")
def route(request: Request, host: str):
    require_general_rate(request)
    return network_memory.route(host)
