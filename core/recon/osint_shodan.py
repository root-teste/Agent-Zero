"""Shodan (somente leitura): informação pública sobre um endereço já autorizado.

A consulta envia o endereço ao Shodan, por isso só é feita para endereços dentro do escopo
(SCAN_ALLOWED_NETWORKS). Endereços privados normalmente não têm registos no Shodan: para
IPs públicos próprios, acrescente-os ao escopo explicitamente. A chave nunca é registada
nem devolvida. Resultados ficam em memória durante 24 horas.
"""
import requests

from ..session import observations
from ..guard import scope
from ..config import settings

SHODAN_HOST_URL = "https://api.shodan.io/shodan/host/"
SHODAN_TTL_SECONDS = 86400


class ShodanUnavailable(Exception):
    pass


def configured() -> bool:
    return bool(settings.SHODAN_API_KEY)


def lookup(address: str, force: bool = False) -> dict:
    if not configured():
        return {"available": False, "error": "Chave Shodan não configurada (SHODAN_API_KEY no .env)."}
    if not isinstance(address, str) or "/" in address:
        return {"available": False, "error": "Indique um único endereço."}
    try:
        addresses = scope.validate_target(address)
    except scope.ScopeDenied as exc:
        return {"available": False, "error": str(exc)}
    if len(addresses) != 1:
        return {"available": False, "error": "Indique um único endereço."}
    ip = addresses[0]

    def produce():
        try:
            response = requests.get(SHODAN_HOST_URL + ip, params={"key": settings.SHODAN_API_KEY},
                                    timeout=(4, 20), allow_redirects=False)
        except requests.RequestException:
            raise ShodanUnavailable("Shodan indisponível neste momento.") from None
        if response.status_code == 404:
            return {"found": False}
        if response.status_code != 200:
            raise ShodanUnavailable("Shodan recusou ou não devolveu a consulta.")
        data = response.json()
        return {"found": True, "ports": sorted(set(data.get("ports", [])))[:100],
                "org": str(data.get("org", ""))[:120], "isp": str(data.get("isp", ""))[:120],
                "hostnames": [str(h)[:200] for h in data.get("hostnames", [])[:20]],
                "vulns": sorted(str(v) for v in data.get("vulns", []))[:50],
                "last_update": str(data.get("last_update", ""))[:40]}

    try:
        result = observations.fresh_or_run(f"osint.shodan:{ip}", SHODAN_TTL_SECONDS, produce, force=force)
    except ShodanUnavailable as exc:
        return {"available": False, "error": str(exc)}
    return {"available": True, "address": ip, **result["value"], "observed_at": result["observed_at"],
            "from_memory": result["from_memory"], "source": "shodan", "classification": "public_lookup",
            "external_delegation": False}
