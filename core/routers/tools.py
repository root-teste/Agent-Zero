from fastapi import APIRouter, Body, HTTPException, Request
from pydantic import ValidationError
from ..toolbox import tools
from ..guard.rate_limiter import require_general_rate, require_chat_rate

router = APIRouter(prefix="/tools")


@router.get("")
def catalog(request: Request):
    require_general_rate(request)
    return tools.catalog()


@router.post("/plan")
def prepare(request: Request, plan: tools.PlanRequest):
    require_general_rate(request)
    return tools.plan(plan)


@router.post("/{tool_id}/run")
async def run(tool_id: str, http_request: Request):
    require_chat_rate(http_request) if tool_id in {"learn.summarize", "learn.flashcards"} else require_general_rate(http_request)
    raw = bytearray()
    async for chunk in http_request.stream():
        raw.extend(chunk)
        if len(raw) > 64000:
            raise HTTPException(413, "Pedido demasiado grande.")
    import json
    try:
        request = json.loads(raw)
        if not isinstance(request, dict):
            raise ValueError()
    except (ValueError, UnicodeError):
        raise HTTPException(422, "Argumentos inválidos.") from None
    if tool_id in tools.WRITE_TOOLS:
        raise HTTPException(403, "Ações de escrita exigem uma proposta e aprovação específica.")
    try:
        return tools.run(tool_id, request)
    except KeyError:
        raise HTTPException(404, "Ferramenta não disponível") from None
    except ValidationError:
        raise HTTPException(422, "Argumentos incompatíveis com a ferramenta.") from None
