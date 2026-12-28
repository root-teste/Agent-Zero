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
from requests.adapters import HTTPAdapter
from urllib3.connection import HTTPConnection, HTTPSConnection
from urllib3.connectionpool import HTTPConnectionPool, HTTPSConnectionPool
from urllib3.exceptions import ConnectTimeoutError, NewConnectionError

from ..guard import command_policy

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


def _private_ip(ip) -> bool:
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return any(ip in network for network in _PRIVATE)


def _resolve(url: str) -> tuple[str, int, list[str]]:
    """Valida a URL e devolve (host, porta, IPs permitidos) resolvidos UMA só vez."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise Blocked("Só URLs http(s) com host.")
    if parts.username or parts.password:
        raise Blocked("Credenciais na URL não são aceitas.")
    try:
        port = parts.port or (443 if parts.scheme == "https" else 80)
    except ValueError as exc:
        raise Blocked("Porta da URL inválida.") from exc
    host = parts.hostname.lower()
    domain_ok = any(host == d or host.endswith("." + d) for d in _allowed_domains())
    try:
        infos = socket.getaddrinfo(host, port)
    except socket.gaierror as exc:
        raise Blocked("Host não resolve.") from exc
    ips: list[str] = []
    for info in infos:
        try:
            ip = ipaddress.ip_address(str(info[4][0]).split("%")[0])
        except (ValueError, IndexError):
            continue
        if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
            ip = ip.ipv4_mapped
        text = str(ip)
        if text not in ips:
            ips.append(text)
    if not ips:
        raise Blocked("Host não resolve.")
    private = all(_private_ip(ipaddress.ip_address(item)) for item in ips)
    if not (private or domain_ok):
        raise Blocked("Destino fora da allowlist (rede própria ou NET_ALLOWED_DOMAINS).")
    return host, port, ips


def check_url(url: str) -> str:
    return _resolve(url)[0]


class _PinnedConnection:
    """Liga-se ao IP já validado, mantendo Host/SNI originais (evita DNS rebinding/TOCTOU)."""
    _pinned_ip: str | None = None

    def _new_conn(self):
        ip = type(self)._pinned_ip
        if not ip:
            return super()._new_conn()
        family = socket.AF_INET6 if ":" in ip else socket.AF_INET
        try:
            sock = socket.socket(family, socket.SOCK_STREAM)
            try:
                sock.settimeout(self.timeout)
                if self.source_address:
                    sock.bind(self.source_address)
                sock.connect((ip, self.port))
            except Exception:
                sock.close()
                raise
        except (socket.timeout, TimeoutError) as exc:
            raise ConnectTimeoutError(self, f"Connection to {self.host} timed out. "
                                            f"(connect timeout={self.timeout})") from exc
        except OSError as exc:
            raise NewConnectionError(self, f"Failed to establish a new connection: {exc}") from exc
        for option in getattr(self, "socket_options", None) or ():
            try:
                sock.setsockopt(*option)
            except OSError:
                pass
        return sock


def _pinned_adapter(ip: str):
    http_conn = type("PinnedHTTPConnection", (_PinnedConnection, HTTPConnection), {"_pinned_ip": ip})
    https_conn = type("PinnedHTTPSConnection", (_PinnedConnection, HTTPSConnection), {"_pinned_ip": ip})
    http_pool = type("PinnedHTTPConnectionPool", (HTTPConnectionPool,), {"ConnectionCls": http_conn})
    https_pool = type("PinnedHTTPSConnectionPool", (HTTPSConnectionPool,), {"ConnectionCls": https_conn})

    class PinnedAdapter(HTTPAdapter):
        def init_poolmanager(self, connections, maxsize, block=False, **pool_kwargs):
            super().init_poolmanager(connections, maxsize, block=block, **pool_kwargs)
            self.poolmanager.pool_classes_by_scheme = {"http": http_pool, "https": https_pool}

    return PinnedAdapter()


def request(method: str, url: str, headers: dict | None = None, body=None, timeout: int = 15) -> dict:
    method = (method or "GET").upper()
    if method not in METHODS:
        raise Blocked("Método não permitido.")
    _host, _port, ips = _resolve(url)
    hdrs = {str(k)[:60]: str(v)[:500] for k, v in (headers or {}).items()
            if str(k).lower() not in ("host", "content-length")}
    kwargs = {"json": body} if isinstance(body, (dict, list)) else ({"data": str(body)[:100_000]} if body else {})
    with requests.Session() as s:
        s.trust_env = False
        adapter = _pinned_adapter(ips[0])
        s.mount("http://", adapter)
        s.mount("https://", adapter)
        r = s.request(method, url, headers=hdrs, timeout=(5, timeout), allow_redirects=False, stream=True, **kwargs)
        raw = r.raw.read(MAX_RESPONSE + 1, decode_content=True) or b""
    truncated = len(raw) > MAX_RESPONSE
    text = raw[:MAX_RESPONSE].decode(r.encoding or "utf-8", errors="replace")
    return {"status": r.status_code, "url": url, "headers": {k: v for k, v in r.headers.items()
                                                             if k.lower() in ("content-type", "location", "server")},
            "body": command_policy.redact(text, MAX_RESPONSE), "truncated": truncated}
