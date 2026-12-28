"""Transporte exclusivo para pacotes públicos canónicos; sem retry/fallback."""
import ipaddress
import json
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field
import requests

from ..config import settings
from .delegation import verify_packet


class DelegationUnavailable(Exception):
    pass


class PublicAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    answer: str = Field(min_length=1, max_length=24000)
    limits: list[str] = Field(max_length=20)


def validate_destination():
    if not settings.EXTERNAL_SPECIALIST_ENABLED:
        raise DelegationUnavailable("Especialista externo desativado")
    if not settings.PUBLIC_DELEGATION_ENABLED:
        raise DelegationUnavailable("Envio externo desativado")
    try:
        address = urlsplit(settings.PUBLIC_AGENT_URL)
        host = address.hostname
        port = address.port
        loopback = False
        if host:
            try:
                loopback = ipaddress.ip_address(host).is_loopback
            except ValueError:
                pass
        if not host or address.username or address.password or address.query or address.fragment:
            raise ValueError()
        if address.path != "/v1/chat/completions" or (address.scheme != "https" and not (address.scheme == "http" and loopback)):
            raise ValueError()
        if not settings.PUBLIC_AGENT_MODEL or len(settings.PUBLIC_AGENT_MODEL) > 200:
            raise ValueError()
    except (ValueError, TypeError):
        raise DelegationUnavailable("Configure destino HTTPS explícito (ou IP loopback HTTP), modelo e endpoint /v1/chat/completions") from None


def send(packet: dict, expected_digest: str):
    if not verify_packet(packet, expected_digest):
        raise DelegationUnavailable("Pacote incompatível com o catálogo público")
    validate_destination()
    headers = {"Content-Type": "application/json"}
    if settings.PUBLIC_AGENT_KEY:
        headers["Authorization"] = "Bearer " + settings.PUBLIC_AGENT_KEY
    payload = {
        "model": settings.PUBLIC_AGENT_MODEL,
        "messages": [
            {"role": "system", "content": "Solve the public task. Do not request private context. Return JSON with answer and limits. Do not invoke tools or delegate."},
            {"role": "user", "content": json.dumps(packet, ensure_ascii=False)},
        ],
        "stream": False,
        "max_tokens": 1200,
    }
    try:
        with requests.Session() as session:
            session.trust_env = False
            with session.post(settings.PUBLIC_AGENT_URL, headers=headers, json=payload,
                              timeout=(3, 60), allow_redirects=False, stream=True) as response:
                if response.status_code != 200:
                    raise DelegationUnavailable("O agente não confirmou uma resposta válida; não repetir automaticamente")
                chunks, size = [], 0
                for chunk in response.iter_content(chunk_size=8192):
                    size += len(chunk)
                    if size > 128_000:
                        raise DelegationUnavailable("Resposta excedeu o limite")
                    chunks.append(chunk)
                data = json.loads(b"".join(chunks))
                message = data["choices"][0]["message"]
                if message.get("tool_calls") or message.get("function_call"):
                    raise ValueError()
                answer = PublicAnswer.model_validate_json(message["content"])
                if any(len(item) > 2000 for item in answer.limits):
                    raise ValueError()
                return {**answer.model_dump(), "trust": "untrusted", "executed": False,
                        "classification": "untrusted", "external_delegation": False}
    except (requests.RequestException, ValueError, KeyError, IndexError, TypeError):
        # Não propagar corpo/URL/chave do provedor para logs ou cliente.
        raise DelegationUnavailable("Resposta externa indisponível ou inválida; não repetir automaticamente") from None
