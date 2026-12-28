from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ..brain import memory
from ..config import settings
from ..guard.rate_limiter import require_general_rate

router = APIRouter(dependencies=[Depends(require_general_rate)])


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=300)
    limit: int = Field(default=5, ge=1, le=20)


@router.post("/memory/search")
def search_memory(request: SearchRequest):
    try:
        results = memory.search(settings.SECOND_BRAIN_ROOT, request.query, request.limit)
    except memory.MemoryUnavailable:
        raise HTTPException(503, "Busca local indisponível. Verifique a configuração do segundo cérebro.") from None
    return {"results": results, "processing": "local_only", "external_delegation": False}
