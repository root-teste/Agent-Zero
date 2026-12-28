"""Sondas de rede leves, em Python puro (sem nmap): portas TCP, certificado TLS e DNS.

Só alvos da rede própria (RFC1918, Tailscale 100.64/10, loopback) — mesma regra do net_client.
Poucas portas por chamada e conexão simples: é verificação de disponibilidade, não varredura.
"""
from __future__ import annotations

import ipaddress
import socket
import ssl
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from .. import database
from . import nodes
from ..integrations.net_client import _PRIVATE, _private_ip

COMMON_PORTS = [22, 53, 80, 443, 445, 3000, 3389, 5432, 8006, 8080, 8443, 9090]
MAX_PORTS = 30
CONNECT_TIMEOUT = 1.5


class ProbeBlocked(ValueError):
    pass


def _target(host: str) -> tuple[str, str]:
    """Resolve id/nome/IP de aparelho do lab para (rótulo, IP privado)."""
    raw = (host or "").strip()
    if not raw or len(raw) > 120 or any(c in raw for c in " /\\;|&`$\n"):
        raise ProbeBlocked("Host inválido.")
    address = None
    with database.SessionLocal() as db:
        node = nodes.resolve(db, raw)
        if node is not None and node.address:
            raw, address = node.id, node.address
    if address is None:
        try:
            address = str(ipaddress.ip_address(raw))
        except ValueError:
            try:
                address = socket.gethostbyname(raw)
            except OSError as exc:
                raise ProbeBlocked("Não consegui resolver esse nome.") from exc
    try:
        ip = ipaddress.ip_address(address)
    except ValueError as exc:
        raise ProbeBlocked("Endereço inválido.") from exc
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    if not _private_ip(ip):
        raise ProbeBlocked("Só verifico aparelhos da rede própria (RFC1918/Tailscale).")
    return raw, str(ip)


def _open(address: str, port: int) -> tuple[int, bool, float | None]:
    started = time.monotonic()
    try:
        with socket.create_connection((address, port), timeout=CONNECT_TIMEOUT):
            return port, True, round((time.monotonic() - started) * 1000, 1)
    except OSError:
        return port, False, None


def check(host: str, ports: list[int] | None = None) -> dict:
    """Quais portas TCP respondem num aparelho próprio (padrão: as mais comuns)."""
    label, address = _target(host)
    wanted = sorted({int(p) for p in (ports or COMMON_PORTS) if 1 <= int(p) <= 65535})[:MAX_PORTS]
    with ThreadPoolExecutor(max_workers=12) as pool:
        results = list(pool.map(lambda p: _open(address, p), wanted))
    opened = [{"port": p, "ms": ms} for p, ok, ms in results if ok]
    return {"host": label, "address": address, "checked": wanted, "open": opened,
            "closed": [p for p, ok, _ in results if not ok], "up": bool(opened)}


def tls(host: str, port: int = 443) -> dict:
    """Certificado TLS de um serviço próprio: para quem é, quem emitiu e quantos dias faltam."""
    from cryptography import x509
    try:
        port = int(port)
    except (TypeError, ValueError):
        raise ProbeBlocked("Porta inválida.") from None
    if not 1 <= port <= 65535:
        raise ProbeBlocked("Porta inválida.")
    label, address = _target(host)
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE          # só lemos o certificado; nada é enviado
    try:
        with socket.create_connection((address, port), timeout=4) as sock:
            with ctx.wrap_socket(sock, server_hostname=label if not label[0].isdigit() else None) as tls_sock:
                der = tls_sock.getpeercert(binary_form=True)
                version = tls_sock.version()
    except (OSError, ssl.SSLError) as exc:
        return {"host": label, "port": port, "available": False, "error": f"sem TLS nessa porta ({type(exc).__name__})"}
    cert = x509.load_der_x509_certificate(der)
    expires = cert.not_valid_after_utc
    days = (expires - datetime.now(timezone.utc)).days
    try:
        names = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value.get_values_for_type(x509.DNSName)
    except x509.ExtensionNotFound:
        names = []
    return {"host": label, "address": address, "port": port, "available": True, "tls": version,
            "subject": cert.subject.rfc4514_string()[:200], "issuer": cert.issuer.rfc4514_string()[:200],
            "self_signed": cert.subject == cert.issuer, "names": names[:12],
            "expires": expires.date().isoformat(), "days_left": days,
            "alert": "vencido" if days < 0 else ("vence em menos de 21 dias" if days < 21 else None)}


def dns(name: str) -> dict:
    """Resolve um nome (usa o DNS do sistema, normalmente o AdGuard do lab)."""
    raw = (name or "").strip().rstrip(".")
    if not raw or len(raw) > 253 or any(c in raw for c in " /\\;|&`$\n"):
        raise ProbeBlocked("Nome inválido.")
    try:
        infos = socket.getaddrinfo(raw, None)
    except OSError:
        return {"name": raw, "resolved": False}
    addresses = sorted({i[4][0] for i in infos})
    return {"name": raw, "resolved": True, "addresses": addresses[:12],
            "private": all(_private_ip(ipaddress.ip_address(a)) for a in addresses)}
