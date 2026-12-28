"""Estado das capacidades do sistema. Só leitura; sem endereços, segredos ou erros internos."""
from fastapi import APIRouter, Request

from ..toolbox import capabilities
from ..guard.rate_limiter import require_general_rate

router = APIRouter(prefix="/capabilities", tags=["capabilities"])


@router.get("")
def list_capabilities(request: Request):
    require_general_rate(request)
    return {"capabilities": capabilities.status(), "external_delegation": False}
