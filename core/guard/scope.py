"""Escopo de rede: só alvos dentro de SCAN_ALLOWED_NETWORKS podem ser tocados.

Regras: IPs, redes (CIDR) e nomes são resolvidos antes de qualquer contacto; um nome só passa se
todos os endereços que resolve estiverem dentro do escopo; redes maiores que MAX_SCAN_HOSTS são
recusadas; o modelo nunca escolhe o escopo, só o servidor.
"""
import ipaddress
import re
import socket

from ..config import settings

MAX_SCAN_HOSTS = 256
HOSTNAME = re.compile(r"^(?=.{1,253}$)([a-zA-Z0-9]([a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?\.)*[a-zA-Z0-9]([a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?$")


class ScopeDenied(ValueError):
    pass


def allowed_networks():
    networks = []
    for item in (settings.SCAN_ALLOWED_NETWORKS or "").split(","):
        item = item.strip()
        if item:
            networks.append(ipaddress.ip_network(item, strict=False))
    if not networks:
        raise ScopeDenied("Nenhuma rede autorizada para esta operação.")
    return networks


def _inside(address, networks) -> bool:
    return any(address in network for network in networks)


def _resolve(hostname: str):
    try:
        infos = socket.getaddrinfo(hostname, None, proto=socket.IPPROTO_TCP)
    except socket.gaierror:
        raise ScopeDenied("Nome não resolvido.") from None
    return sorted({ipaddress.ip_address(info[4][0]) for info in infos})


def validate_target(target: str) -> list:
    """Devolve a lista de endereços (str) autorizados. Recusa tudo o resto."""
    if not isinstance(target, str) or not target.strip() or len(target) > 253:
        raise ScopeDenied("Alvo inválido.")
    target = target.strip()
    networks = allowed_networks()
    if "/" in target:
        try:
            network = ipaddress.ip_network(target, strict=False)
        except ValueError:
            raise ScopeDenied("Rede inválida.") from None
        if network.num_addresses > MAX_SCAN_HOSTS:
            raise ScopeDenied("Rede demasiado grande para uma única operação.")
        if not any(network.subnet_of(allowed) for allowed in networks if network.version == allowed.version):
            raise ScopeDenied("Rede fora do escopo autorizado.")
        return [str(address) for address in network.hosts()] if network.num_addresses > 2 else [str(network.network_address)]
    try:
        address = ipaddress.ip_address(target)
    except ValueError:
        if not HOSTNAME.match(target):
            raise ScopeDenied("Nome de alvo inválido.") from None
        addresses = _resolve(target)
        if not addresses or not all(_inside(address, networks) for address in addresses):
            raise ScopeDenied("Nome resolve para fora do escopo autorizado.")
        return [str(address) for address in addresses]
    if not _inside(address, networks):
        raise ScopeDenied("Endereço fora do escopo autorizado.")
    return [str(address)]
