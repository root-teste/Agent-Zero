"""Gateway do modelo local: API compatível com OpenAI (Chat Completions) na frente do Ollama.

Serve para o 9Router/Paperclip usarem o modelo da GPU local como "Custom model provider",
sem acesso direto ao Ollama, às ferramentas, à memória ou ao segundo cérebro.

Regras:
- Só texto: pedidos com tools/functions/tool_choice são recusados; respostas com tool_calls também.
- Chave própria (MODEL_GATEWAY_KEY), separada da API principal e do MCP; sem exceção por IP.
- Só modelos da lista MODEL_GATEWAY_MODELS (padrão: OLLAMA_MODEL). Nunca o perfil Laboratório.
- Uma geração por vez (a GPU é uma só); quem chega com a GPU ocupada espera até
  MODEL_GATEWAY_QUEUE_WAIT segundos e depois recebe 503.
- Limites de corpo, de max_tokens, de pedidos por minuto e de tamanho da resposta.
- O log de auditoria guarda só tamanhos e duração, nunca o conteúdo.

Uso:
    MODEL_GATEWAY_KEY=<chave> MODEL_GATEWAY_HOST=0.0.0.0 python -m core.model_gateway
"""
from __future__ import annotations

import hmac
import json
import os
import threading
import time
from typing import Literal

import requests
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .guard.rate_limiter import RateLimiter

LOOPBACK = ("127.0.0.1", "localhost", "::1")
FORBIDDEN_FIELDS = ("tools", "tool_choice", "functions", "function_call", "parallel_tool_calls")
MAX_RESPONSE_BYTES = 512_000


def _int(name: str, default: int) -> int:
    try:
        return max(1, int(os.getenv(name, str(default))))
    except ValueError:
        return default


class GatewayConfig:
    """Lida do ambiente a cada build_app (os testes trocam o ambiente)."""

    def __init__(self):
        self.key = os.getenv("MODEL_GATEWAY_KEY", "").strip()
        self.ollama_url = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
        default_model = os.getenv("OLLAMA_MODEL", "qwen3.5:9b")
        names = os.getenv("MODEL_GATEWAY_MODELS", default_model)
        lab = os.getenv("OLLAMA_LAB_MODEL", "").strip()
        self.models = [m.strip() for m in names.split(",") if m.strip() and m.strip() != lab]
        self.max_body = _int("MODEL_GATEWAY_MAX_BODY", 256_000)
        self.max_tokens = _int("MODEL_GATEWAY_MAX_TOKENS", 2048)
        self.rpm = _int("MODEL_GATEWAY_RPM", 30)
        self.timeout = _int("MODEL_GATEWAY_TIMEOUT", 180)
        self.queue_wait = _int("MODEL_GATEWAY_QUEUE_WAIT", 60)
        self.num_ctx = _int("OLLAMA_NUM_CTX", 8192)
        # Modelos com raciocínio (qwen3.5) gastam o orçamento pensando; desligado por padrão.
        self.reasoning = os.getenv("MODEL_GATEWAY_REASONING", "false").lower() == "true"


class Message(BaseModel):
    model_config = ConfigDict(extra="ignore")
    role: Literal["system", "user", "assistant"]
    content: str = Field(max_length=200_000)


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    model: str = Field(min_length=1, max_length=200)
    messages: list[Message] = Field(min_length=1, max_length=200)
    max_tokens: int | None = Field(default=None, ge=1)
    max_completion_tokens: int | None = Field(default=None, ge=1)
    temperature: float | None = Field(default=None, ge=0, le=2)
    top_p: float | None = Field(default=None, gt=0, le=1)
    stop: str | list[str] | None = None
    stream: bool = False


def _error(status: int, message: str, kind: str = "invalid_request_error") -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": {"message": message, "type": kind}})


def _audit(status: str, **detail) -> None:
    try:
        from .logging_config import audit
        audit.event("model_gateway.request", actor="gateway", status=status, detail=detail)
    except Exception:  # noqa: BLE001 - auditoria nunca derruba o pedido
        pass


def build_app(config: GatewayConfig | None = None, post=None) -> FastAPI:
    """`post` permite injetar o transporte nos testes (padrão: requests sem proxy do ambiente)."""
    cfg = config or GatewayConfig()
    limiter = RateLimiter(max_requests=cfg.rpm, window_seconds=60)
    gpu = threading.Semaphore(1)

    def _default_post(url, payload):
        with requests.Session() as session:
            session.trust_env = False
            with session.post(url, json=payload, timeout=(3, cfg.timeout), allow_redirects=False,
                              stream=True) as response:
                chunks, size = [], 0
                for chunk in response.iter_content(chunk_size=16384):
                    size += len(chunk)
                    if size > MAX_RESPONSE_BYTES:
                        raise ValueError("resposta grande demais")
                    chunks.append(chunk)
                return response.status_code, json.loads(b"".join(chunks) or b"{}")

    transport = post or _default_post
    app = FastAPI(title="Agente Zero — gateway do modelo local", docs_url=None, redoc_url=None,
                  openapi_url=None)

    def _authorized(request: Request) -> bool:
        if not cfg.key:
            return False
        auth = request.headers.get("authorization", "").strip()
        presented = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
        return bool(presented) and hmac.compare_digest(presented.encode(), cfg.key.encode())

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.get("/v1/models")
    def list_models(request: Request):
        if not _authorized(request):
            return _error(401, "Chave inválida", "authentication_error")
        return {"object": "list",
                "data": [{"id": m, "object": "model", "owned_by": "local"} for m in cfg.models]}

    @app.post("/v1/chat/completions")
    async def chat_completions(request: Request):
        if not _authorized(request):
            return _error(401, "Chave inválida", "authentication_error")
        allowed, retry = limiter.check("gateway")
        if not allowed:
            return JSONResponse(status_code=429, headers={"Retry-After": str(retry)},
                                content={"error": {"message": "Limite de pedidos", "type": "rate_limit_error"}})
        body = await request.body()
        if len(body) > cfg.max_body:
            return _error(413, "Pedido grande demais")
        try:
            raw = json.loads(body or b"{}")
        except ValueError:
            return _error(400, "JSON inválido")
        if not isinstance(raw, dict):
            return _error(400, "JSON inválido")
        if any(raw.get(field) for field in FORBIDDEN_FIELDS):
            return _error(400, "Ferramentas não são aceitas neste gateway (só texto)")
        try:
            chat = ChatRequest.model_validate(raw)
        except ValidationError:
            return _error(400, "Pedido fora do formato aceito (mensagens de texto system/user/assistant)")
        if chat.stream:
            return _error(400, "stream=true ainda não é suportado; use stream=false")
        if chat.model not in cfg.models:
            return _error(404, "Modelo não disponível neste gateway", "not_found_error")

        asked = chat.max_completion_tokens or chat.max_tokens or cfg.max_tokens
        options = {"num_predict": min(asked, cfg.max_tokens), "num_ctx": cfg.num_ctx}
        for name in ("temperature", "top_p"):
            value = getattr(chat, name)
            if value is not None:
                options[name] = value
        if chat.stop is not None:
            options["stop"] = [chat.stop] if isinstance(chat.stop, str) else chat.stop[:4]
        # API nativa do Ollama (/api/chat): é a única que respeita think=false.
        payload = {"model": chat.model, "messages": [m.model_dump() for m in chat.messages],
                   "stream": False, "think": cfg.reasoning, "options": options}

        if not await run_in_threadpool(gpu.acquire, True, cfg.queue_wait):
            _audit("busy", in_bytes=len(body))
            return JSONResponse(status_code=503, headers={"Retry-After": "30"},
                                content={"error": {"message": "Modelo local ocupado", "type": "overloaded_error"}})
        started = time.monotonic()
        try:
            status, data = await run_in_threadpool(transport, cfg.ollama_url + "/api/chat", payload)
        except Exception:  # noqa: BLE001 - nunca devolver detalhes internos
            _audit("unavailable", in_bytes=len(body))
            return _error(502, "Modelo local indisponível", "api_error")
        finally:
            gpu.release()
        elapsed = round(time.monotonic() - started, 2)
        if status != 200 or not isinstance(data, dict):
            _audit("upstream_error", in_bytes=len(body), seconds=elapsed)
            return _error(502, "Modelo local não respondeu corretamente", "api_error")
        try:
            message = data["message"]
            if message.get("tool_calls") or message.get("function_call"):
                raise ValueError("tool_calls")
            content = message.get("content")
            if not isinstance(content, str):
                raise ValueError("conteúdo")
        except (KeyError, TypeError, AttributeError, ValueError):
            _audit("invalid_upstream", in_bytes=len(body), seconds=elapsed)
            return _error(502, "Resposta do modelo fora do formato esperado", "api_error")
        reason = "length" if data.get("done_reason") == "length" else "stop"
        result = {
            "id": f"chatcmpl-az-{int(time.time() * 1000)}",
            "object": "chat.completion",
            "created": int(time.time()),
            "model": chat.model,
            "choices": [{"index": 0, "message": {"role": "assistant", "content": content},
                         "finish_reason": reason}],
        }
        prompt, completion = data.get("prompt_eval_count"), data.get("eval_count")
        if isinstance(prompt, int) and isinstance(completion, int):
            result["usage"] = {"prompt_tokens": prompt, "completion_tokens": completion,
                               "total_tokens": prompt + completion}
        _audit("ok", in_bytes=len(body), seconds=elapsed, usage=result.get("usage"))
        return result

    return app


def main() -> None:
    import uvicorn

    host = os.getenv("MODEL_GATEWAY_HOST", "127.0.0.1")
    port = int(os.getenv("MODEL_GATEWAY_PORT", "8079"))
    cfg = GatewayConfig()
    if not cfg.key:
        raise SystemExit("Defina MODEL_GATEWAY_KEY (chave própria do gateway) antes de iniciar.")
    if not cfg.models:
        raise SystemExit("Nenhum modelo liberado em MODEL_GATEWAY_MODELS.")
    print(f"Gateway do modelo local em http://{host}:{port}/v1 (modelos: {', '.join(cfg.models)})")
    uvicorn.run(build_app(cfg), host=host, port=port, log_level="warning")


if __name__ == "__main__":
    main()
