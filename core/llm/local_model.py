"""Inferência privada: endpoint loopback, sem proxies, redirects ou fallback.

chat() devolve a resposta completa. iter_chat() é um gerador que devolve cada fragmento
à medida que o modelo o produz, e pode ser cancelado por um Event.
"""
import ipaddress
import json
from contextlib import contextmanager
from contextvars import ContextVar
from time import monotonic
from threading import Event, Lock
from urllib.parse import urlsplit

import requests

from ..config import settings
from . import inference_metrics
_reasoning_override = ContextVar('reasoning_override', default=None)
# ~3 caracteres por token, deixando folga para a resposta.
MAX_PROMPT_CHARS = max(32000, (settings.OLLAMA_NUM_CTX - 4096) * 3)
MAX_STREAM_SECONDS = 180
MAX_OUTPUT_CHARS = 24000

_output_budget = ContextVar('output_budget', default=None)


@contextmanager
def output_tokens(limit):
    """Orçamento de saída para uma tarefa específica (ex.: extração de memória devolve listas longas)."""
    token = _output_budget.set(max(256, min(int(limit), 8192)))
    try:
        yield
    finally:
        _output_budget.reset(token)


@contextmanager
def reasoning_mode(enabled):
    token = _reasoning_override.set(enabled)
    try:
        yield
    finally:
        _reasoning_override.reset(token)


class ModelUnavailable(Exception):
    pass


class ToolCallUnparsed(ModelUnavailable):
    """O Ollama devolveu 500 na chamada nativa de ferramentas (ex.: "qwen3.5 tool call parsing failed",
    quando o modelo escreve <parameter> antes de <function>). O serviço está de pé; a etapa pode ser
    refeita no modo JSON, que não passa pelo parser de ferramentas do Ollama."""


class GenerationBudgetExceeded(ModelUnavailable):
    pass


class GenerationCancelled(Exception):
    pass


# Registo global de gerações ativas, por conversa, para cancelamento externo.
_active_generations: dict[int, Event] = {}
_generations_lock = Lock()


def register_generation(conversation_id: int) -> Event:
    cancel = Event()
    with _generations_lock:
        previous = _active_generations.get(conversation_id)
        if previous is not None:
            previous.set()          # uma nova geração na mesma conversa cancela a anterior
        _active_generations[conversation_id] = cancel
    return cancel


def unregister_generation(conversation_id: int, cancel: Event) -> None:
    with _generations_lock:
        if _active_generations.get(conversation_id) is cancel:
            _active_generations.pop(conversation_id, None)


def cancel_generation(conversation_id: int) -> bool:
    with _generations_lock:
        cancel = _active_generations.pop(conversation_id, None)
    if cancel is None:
        return False
    cancel.set()
    return True


def _validate_endpoint():
    address = urlsplit(settings.OLLAMA_URL)
    try:
        local = ipaddress.ip_address(address.hostname).is_loopback
    except ValueError:
        local = False
    if address.scheme != "http" or not local or address.username or address.password or address.path not in ("", "/") or address.query or address.fragment:
        raise ModelUnavailable("Configure Ollama num endereço IP de loopback, sem redirecionamentos.")


def _validate_model(model):
    model = model or settings.OLLAMA_MODEL
    if model not in (settings.OLLAMA_MODEL, settings.OLLAMA_LAB_MODEL):
        raise ModelUnavailable("Modelo não configurado no servidor.")
    if "cloud" in model.lower():
        raise ModelUnavailable("Modelos cloud não são permitidos no núcleo privado.")
    return model


def _payload(messages, model, stream, json_mode, reasoning_override=None):
    # Limita texto em todos os consumidores (chat, ferramentas, visão). Imagens têm limites próprios.
    if sum(len(item.get("content", "")) for item in messages) > MAX_PROMPT_CHARS:
        raise ModelUnavailable("O contexto excede o limite local; reduza o pedido.")
    override = _reasoning_override.get() if reasoning_override is None else reasoning_override
    reasoning = (settings.OLLAMA_REASONING or (json_mode and settings.OLLAMA_STRUCTURED_REASONING)) if override is None else override
    body = {"model": model, "messages": messages, "stream": stream, "think": reasoning,
            "keep_alive": settings.OLLAMA_KEEP_ALIVE,
            "options": {"num_ctx": settings.OLLAMA_NUM_CTX, "num_predict": max(4096, settings.OLLAMA_NUM_PREDICT) if reasoning else settings.OLLAMA_NUM_PREDICT}}
    if _output_budget.get() is not None:
        body["options"]["num_predict"] = _output_budget.get()
    if json_mode:
        body["format"] = "json"
        if override is False:
            # Decisão de ferramenta/extração: determinística. Os padrões do modelo (temperature 1,
            # presence_penalty 1.5) são para conversa e fazem-no inventar alvos e variar argumentos.
            # repeat_penalty leve é obrigatório: com penalidade zero a extração repete itens até o limite.
            body["options"].update(temperature=0.2, presence_penalty=0.0, repeat_penalty=1.1, top_p=0.9)
    return body


def _tool_payload(messages, model, tools):
    if sum(len(str(item.get("content", ""))) for item in messages) > MAX_PROMPT_CHARS:
        raise ModelUnavailable("O contexto excede o limite local; reduza o pedido.")
    return {"model": model, "messages": messages, "stream": False, "think": False,
            "keep_alive": settings.OLLAMA_KEEP_ALIVE, "tools": tools,
            "options": {"num_ctx": settings.OLLAMA_NUM_CTX, "num_predict": 1536, "temperature": 0.2,
                        "presence_penalty": 0.0, "repeat_penalty": 1.1, "top_p": 0.9}}


@inference_metrics.measured
def chat_tools(messages, model=None, tools=None):
    """Chamada de ferramentas NATIVA do Ollama. Devolve (mensagem do assistente, modelo): a mensagem
    traz `content` e, se o modelo decidiu agir, `tool_calls` [{function: {name, arguments}}]."""
    _ensure_ready()
    model = _validate_model(model)
    try:
        deadline = _generation_deadline.get()
        remaining = 180 if deadline is None else deadline - monotonic()
        if remaining <= 0:
            raise GenerationBudgetExceeded("O orçamento de tempo da tarefa terminou.")
        with requests.Session() as session:
            session.trust_env = False
            inference_metrics.transport_started()
            response = session.post(settings.OLLAMA_URL.rstrip("/") + "/api/chat",
                                    json=_tool_payload(messages, model, tools or []),
                                    timeout=(min(3, remaining), min(180, remaining)), allow_redirects=False)
        if response.status_code == 500:
            raise ToolCallUnparsed("O Ollama não conseguiu interpretar a chamada de ferramenta do modelo.")
        if response.status_code != 200:
            raise ModelUnavailable("O modelo local está indisponível. Verifique o serviço e os pesos instalados.")
        data = response.json()
        inference_metrics.observe(data)
        message = data["message"]
        if not isinstance(message, dict) or not (message.get("content") or message.get("tool_calls")):
            raise ValueError("empty")
        return message, data.get("model", model)
    except ModelUnavailable:
        raise
    except (requests.RequestException, ValueError, KeyError, TypeError):
        deadline = _generation_deadline.get()
        if deadline is not None and monotonic() >= deadline:
            raise GenerationBudgetExceeded("O orçamento de tempo da tarefa terminou.") from None
        raise ModelUnavailable("Não foi possível obter uma resposta válida do modelo local.") from None


def _ensure_ready():
    if not settings.LOCAL_MODEL_ENABLED:
        raise ModelUnavailable("Modelo local desativado nas definições do servidor.")
    _validate_endpoint()


CHAT_ATTEMPTS = 2
_generation_deadline = ContextVar("generation_deadline", default=None)


@contextmanager
def generation_budget(deadline):
    token = _generation_deadline.set(deadline)
    try:
        yield
    finally:
        _generation_deadline.reset(token)


def _post_chat(messages, model, json_mode):
    """Só repetir timeout de estabelecimento da ligação; falha ambígua pode já ter consumido GPU."""
    last_error = None
    payload = _payload(messages, model, False, json_mode)
    for _ in range(CHAT_ATTEMPTS):
        deadline = _generation_deadline.get()
        remaining = 180 if deadline is None else deadline - monotonic()
        if remaining <= 0:
            raise GenerationBudgetExceeded("O orçamento de tempo da tarefa terminou.")
        try:
            with requests.Session() as session:
                session.trust_env = False
                inference_metrics.transport_started()
                return session.post(settings.OLLAMA_URL.rstrip("/") + "/api/chat",
                                    json=payload,
                                    timeout=(min(3, remaining), min(180, remaining)), allow_redirects=False)
        except requests.ConnectTimeout as exc:
            last_error = exc
    raise last_error


@inference_metrics.measured
def chat(messages, model=None, json_mode=False):
    """Geração síncrona; devolve (conteúdo, modelo efetivo)."""
    _ensure_ready()
    model = _validate_model(model)
    try:
        response = _post_chat(messages, model, json_mode)
        if response.status_code != 200:
            raise ModelUnavailable("O modelo local está indisponível. Verifique o serviço e os pesos instalados.")
        data = response.json()
        inference_metrics.observe(data)
        if data.get('done_reason') == 'length':
            raise ModelUnavailable('O modelo atingiu o limite de geração sem concluir a resposta.')
        content = data["message"]["content"]
        if not isinstance(content, str) or not content.strip():
            raise ValueError("empty")
        return content[:24000], data.get("model", model)
    except ModelUnavailable:
        raise
    except (requests.RequestException, ValueError, KeyError, TypeError):
        deadline = _generation_deadline.get()
        if deadline is not None and monotonic() >= deadline:
            raise GenerationBudgetExceeded("O orçamento de tempo da tarefa terminou.") from None
        raise ModelUnavailable("Não foi possível obter uma resposta válida do modelo local.") from None


@inference_metrics.measured_stream
def iter_chat(messages, model=None, cancel_event=None, json_mode=False, reasoning_override=None):
    """Gerador: produz ("chunk", texto) à medida que chega, e no fim ("done", modelo efetivo)."""
    _ensure_ready()
    model = _validate_model(model)
    produced = False
    completed, output_chars = False, 0
    deadline = monotonic() + MAX_STREAM_SECONDS
    if cancel_event is not None and cancel_event.is_set():
        raise GenerationCancelled("Geração cancelada pelo utilizador")
    try:
        with requests.Session() as session:
            session.trust_env = False
            payload = _payload(messages, model, True, json_mode, reasoning_override)
            inference_metrics.transport_started()
            response = session.post(settings.OLLAMA_URL.rstrip("/") + "/api/chat",
                                    json=payload,
                                    timeout=(3, 180), allow_redirects=False, stream=True)
            try:
                if response.status_code != 200:
                    raise ModelUnavailable("O modelo local está indisponível. Verifique o serviço e os pesos instalados.")
                actual = model
                for line in response.iter_lines():
                    if cancel_event is not None and cancel_event.is_set():
                        raise GenerationCancelled("Geração cancelada pelo utilizador")
                    if monotonic() >= deadline:
                        raise GenerationBudgetExceeded("O orçamento de tempo da geração terminou.")
                    if not line:
                        continue
                    try:
                        data = json.loads(line.decode("utf-8"))
                    except (ValueError, UnicodeDecodeError):
                        raise ModelUnavailable("Resposta de geração inválida.") from None
                    if not isinstance(data, dict) or data.get("error"):
                        raise ModelUnavailable("Resposta de geração inválida.")
                    if data.get("done") is True:
                        inference_metrics.observe(data)
                        if data.get('done_reason') == 'length':
                            raise ModelUnavailable('O modelo atingiu o limite de geração sem concluir a resposta.')
                        actual = data.get("model", model)
                        completed = True
                        break
                    message = data.get("message") or {}
                    if not isinstance(message, dict):
                        raise ModelUnavailable("Resposta de geração inválida.")
                    piece, thinking = message.get("content", ""), message.get("thinking", "")
                    if not isinstance(piece, str) or not isinstance(thinking, str):
                        raise ModelUnavailable("Resposta de geração inválida.")
                    output_chars += len(piece) + len(thinking)
                    if output_chars > MAX_OUTPUT_CHARS:
                        raise ModelUnavailable("O modelo excedeu o limite de saída local.")
                    if piece:
                        produced = True
                        yield "chunk", piece
                if cancel_event is not None and cancel_event.is_set():
                    raise GenerationCancelled("Geração cancelada pelo utilizador")
                if not produced or not completed:
                    raise ModelUnavailable("O modelo local não produziu conteúdo")
                yield "done", actual
            finally:
                response.close()
    except requests.RequestException:
        raise ModelUnavailable("Ligação ao modelo local interrompida") from None


def chat_stream(messages, model=None, cancel_event=None, on_chunk=None):
    """Compatibilidade: junta os fragmentos de iter_chat e devolve (texto, modelo)."""
    parts, actual = [], None
    for kind, value in iter_chat(messages, model=model, cancel_event=cancel_event):
        if kind == "chunk":
            parts.append(value)
            if on_chunk:
                on_chunk(value)
        else:
            actual = value
    return "".join(parts)[:24000], actual
