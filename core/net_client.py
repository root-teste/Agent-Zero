"""Cliente HTTP da sessão, com allowlist (requisições e consultas pedidas pelo agente).

Permitido: endereços privados (RFC1918), Tailscale (100.64.0.0/10), loopback e domínios em
NET_ALLOWED_DOMAINS (ex.: "homelab.example,api.github.com"). O host é resolvido e TODOS os IPs
precisam passar (evita DNS que aponta para fora). Sem redirects; resposta limitada a 256 KB.
GET/HEAD = leitura; demais métodos = mudança (pede confirmação).
"""
from __future__ import annotations

import ipaddress
import os
import socket
from urllib.parse import urlsplit

import requests

from . import command_policy

MAX_RESPONSE = 256 * 1024
_PRIVATE = [ipaddress.ip_network(n) for n in
            ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10", "127.0.0.0/8", "::1/128", "fd00::/8")]
READ_METHODS = {"GET", "HEAD"}
METHODS = READ_METHODS | {"POST", "PUT", "PATCH", "DELETE"}


class Blocked(Exception):
    pass


def _allowed_domains() -> list[str]:
    return [d.strip().lower().lstrip(".") for d in os.getenv("NET_ALLOWED_DOMAINS", "").split(",") if d.strip()]


def risk(method: str) -> str:
    m = (method or "GET").upper()
    if m in READ_METHODS:
        return command_policy.READ
    return command_policy.DESTRUCTIVE if m == "DELETE" else command_policy.CHANGE


def check_url(url: str) -> str:
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise Blocked("Só URLs http(s) com host.")
    if parts.username or parts.password:
        raise Blocked("Credenciais na URL não são aceitas.")
    host = parts.hostname.lower()
    domain_ok = any(host == d or host.endswith("." + d) for d in _allowed_domains())
    try:
        infos = socket.getaddrinfo(host, parts.port or (443 if parts.scheme == "https" else 80))
    except socket.gaierror as exc:
        raise Blocked("Host não resolve.") from exc
    ips = {ipaddress.ip_address(i[4][0].split("%")[0]) for i in infos}
    private = all(any(ip in n for n in _PRIVATE) for ip in ips)
    if not (private or domain_ok):
        raise Blocked("Destino fora da allowlist (rede própria ou NET_ALLOWED_DOMAINS).")
    return host


def request(method: str, url: str, headers: dict | None = None, body=None, timeout: int = 15) -> dict:
    method = (method or "GET").upper()
    if method not in METHODS:
        raise Blocked("Método não permitido.")
    check_url(url)
    hdrs = {str(k)[:60]: str(v)[:500] for k, v in (headers or {}).items()
            if str(k).lower() not in ("host", "content-length")}
    kwargs = {"json": body} if isinstance(body, (dict, list)) else ({"data": str(body)[:100_000]} if body else {})
    with requests.Session() as s:
        s.trust_env = False
        r = s.request(method, url, headers=hdrs, timeout=(5, timeout), allow_redirects=False, stream=True, **kwargs)
        raw = r.raw.read(MAX_RESPONSE + 1, decode_content=True) or b""
    truncated = len(raw) > MAX_RESPONSE
    text = raw[:MAX_RESPONSE].decode(r.encoding or "utf-8", errors="replace")
    return {"status": r.status_code, "url": url, "headers": {k: v for k, v in r.headers.items()
                                                             if k.lower() in ("content-type", "location", "server")},
            "body": command_policy.redact(text, MAX_RESPONSE), "truncated": truncated}
