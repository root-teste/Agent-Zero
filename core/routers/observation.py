"""Pedidos explícitos, sem ativação automática de dispositivos."""
from typing import Literal
from threading import Lock
from fastapi import APIRouter, Request, HTTPException
from pydantic import BaseModel, Field, ConfigDict, ValidationError
from ..media import observation
from ..llm import local_model
from ..config import settings
from ..guard.rate_limiter import require_chat_rate
from .chat import generation_lock

router = APIRouter(prefix="/observation")
audio_lock = Lock()


class SelectedMedia(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["image", "audio"]
    consent: Literal[True]
    audio_language: Literal["auto", "pt", "en"] = "auto"
    media_base64: str = Field(min_length=1, max_length=8_388_608)
    question: str = Field(default="Descreva o que observa e indique as limitações da análise.", min_length=1, max_length=1500)


@router.post("/analyze")
async def analyze(request: Request):
    require_chat_rate(request)
    if not settings.OBSERVATION_ENABLED:
        raise HTTPException(503, "Observação local desativada.")
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > 8_400_000:
            raise HTTPException(413, "Pedido demasiado grande.")
    try:
        media = SelectedMedia.model_validate_json(body)
        raw = observation.decode_media(media.media_base64)
    except (ValidationError, observation.InvalidMedia):
        raise HTTPException(422, "Envie uma captura ou áudio válido com autorização explícita.") from None
    # CPU/transporte síncronos fora do event loop para manter API responsiva.
    from starlette.concurrency import run_in_threadpool
    lock = generation_lock if media.kind == "image" else audio_lock
    if not lock.acquire(blocking=False):
        raise HTTPException(409, "Análise ocupada. Aguarde o pedido atual.")
    try:
        if media.kind == "image":
            return await run_in_threadpool(observation.analyze_image, raw, media.question)
        if media.audio_language == "auto":
            return await run_in_threadpool(observation.transcribe, raw)
        return await run_in_threadpool(observation.transcribe, raw, media.audio_language)
    except observation.InvalidMedia:
        raise HTTPException(422, "Formato inválido ou fora dos limites permitidos.") from None
    except (observation.AudioUnavailable, local_model.ModelUnavailable):
        raise HTTPException(503, "O processamento local está indisponível.") from None
    finally:
        lock.release()
