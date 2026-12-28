"""Explicit private HTTP reachability profiles. No credentials, content, or write endpoints."""
from pathlib import Path
import ssl
import threading
from urllib.parse import urlsplit

import requests

from ..guard import private_connections

SERVICES = ("n8n", "nextcloud", "firefly", "mealie", "grafana", "prometheus", "adguard",
            "vaultwarden", "navidrome", "metube", "chatwoot", "evolution", "npm")
TOOLS = {"automation.n8n" if name == "n8n" else "homelab." + name: name for name in SERVICES}
_lock = threading.Lock()


def profiles(strict=False):
    try:
        value = private_connections.load("service_monitors")
    except private_connections.ConnectionUnavailable:
        if strict and private_connections.configured("service_monitors"):
            raise
        return {}
    value = value.get("profiles", {})
    invalid = not isinstance(value, dict) or any(key not in SERVICES for key in value)
    if not invalid:
        invalid = any(not isinstance(item, dict) or set(item) != {"origin", "allow_http", "ca_file"}
                      or not isinstance(item["origin"], str) or type(item["allow_http"]) is not bool
                      or not isinstance(item["ca_file"], str) for item in value.values())
    if invalid:
        if strict:
            raise private_connections.ConnectionUnavailable("Configuração de serviços incompatível.")
        return {}
    return value


def validate_origin(url, allow_http):
    origin = private_connections.private_url(url, allow_http)
    parts = urlsplit(origin)
    if parts.path not in ("", "/"):
        raise private_connections.ConnectionUnavailable("Use apenas a origem privada, sem caminho.")
    return origin


def ca_path(value):
    if not value:
        return True
    path = Path(value).expanduser().resolve()
    if not path.is_file() or path.stat().st_size > 128000:
        raise private_connections.ConnectionUnavailable("CA local indisponível.")
    data = path.read_bytes()
    if b"PRIVATE KEY" in data or b"BEGIN CERTIFICATE" not in data:
        raise private_connections.ConnectionUnavailable("Forneça somente certificado CA público.")
    try:
        ssl.create_default_context(cafile=str(path))
    except (ssl.SSLError, OSError):
        raise private_connections.ConnectionUnavailable("CA local inválida.") from None
    return str(path)


def configure(service, url, allow_http=False, ca_file=""):
    if service not in SERVICES or type(allow_http) is not bool:
        raise private_connections.ConnectionUnavailable("Serviço inválido.")
    origin = validate_origin(url, allow_http)
    ca_path(ca_file)
    if urlsplit(origin).scheme == "http" and ca_file:
        raise private_connections.ConnectionUnavailable("HTTP não usa CA; prefira HTTPS.")
    with _lock:
        current = profiles(strict=True)
        current[service] = {"origin": origin, "allow_http": allow_http, "ca_file": ca_file}
        private_connections.save("service_monitors", {"profiles": current})
    return {"configured": True, "service": service, "scope": "http_reachability_only", "statistics_available": False}


def revoke(service):
    if service not in SERVICES:
        raise private_connections.ConnectionUnavailable("Serviço inválido.")
    with _lock:
        current = profiles(strict=True)
        current.pop(service, None)
        private_connections.save("service_monitors", {"profiles": current})
    return {"configured": False, "service": service}


def status():
    current = profiles()
    return {service: {"configured": service in current, "scope": "http_reachability_only",
                      "statistics_available": False} for service in SERVICES}


def read(service):
    profile = profiles().get(service)
    base = {"scope": "private_http_reachability", "service": service, "statistics_available": False,
            "credentials_sent": False, "response_body_read": False, "health_confirmed": False}
    if profile is None:
        return {**base, "available": False, "state": "not_configured"}
    try:
        origin = validate_origin(profile["origin"], profile["allow_http"])
        verify = ca_path(profile.get("ca_file", ""))
        with requests.Session() as session:
            session.trust_env = False
            # HEAD support varies; GET headers only, never consume the private response body.
            with session.get(origin + "/", verify=verify, timeout=(2, 3), stream=True,
                             allow_redirects=False, headers={"Accept": "*/*"}) as response:
                code = response.status_code
                if type(code) is not int or not 100 <= code <= 599:
                    raise ValueError()
        state = ("reachable" if 200 <= code < 300 else "redirect_not_followed" if 300 <= code < 400
                 else "authentication_required" if code in (401, 403) else "http_error")
        return {**base, "available": True, "state": state, "http_status": code,
                "operational": None}
    except requests.exceptions.SSLError:
        return {**base, "available": False, "state": "tls_untrusted_or_invalid"}
    except (requests.RequestException, private_connections.ConnectionUnavailable, OSError, ValueError, KeyError, TypeError):
        return {**base, "available": False, "state": "connection_unavailable"}


def overview():
    current = status()
    return {"available": True, "scope": "local_monitor_configuration", "services": current,
            "configured_count": sum(item["configured"] for item in current.values()),
            "live_queries_executed": False, "coverage_complete": False, "health_confirmed": False}


ADAPTERS = {tool: (lambda name=name: read(name)) for tool, name in TOOLS.items()}
ADAPTERS["homelab.overview"] = overview
