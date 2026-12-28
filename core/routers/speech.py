from threading import Lock
from typing import Literal
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.concurrency import run_in_threadpool
from ..media import speech
from ..media import speech_language
from ..guard.rate_limiter import require_chat_rate

router = APIRouter(prefix="/speech")
speech_lock = Lock()


class SpeechRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=1200)
    consent: Literal[True]
    language: Literal["auto", "pt-BR", "en-US"] = "auto"


@router.post("/synthesize")
async def synthesize(request: Request):
    require_chat_rate(request)
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > 12000:
            raise HTTPException(413, "Pedido demasiado grande.")
    try:
        selected = SpeechRequest.model_validate_json(body)
    except ValidationError:
        raise HTTPException(422, "Selecione texto até 1200 caracteres e autorize a síntese local.") from None
    if not speech_lock.acquire(blocking=False):
        raise HTTPException(409, "Síntese ocupada. Aguarde o pedido atual.")
    try:
        actual_language = await run_in_threadpool(speech_language.resolve, selected.text, selected.language)
        if actual_language == "pt-BR":
            audio = await run_in_threadpool(speech.synthesize, selected.text)
        else:
            audio = await run_in_threadpool(speech.synthesize, selected.text, actual_language)
        return Response(audio, media_type="audio/wav", headers={"Cache-Control": "no-store", "Content-Language": actual_language})
    except speech.SpeechUnavailable:
        raise HTTPException(503, "Síntese de voz local indisponível.") from None
    finally:
        speech_lock.release()
