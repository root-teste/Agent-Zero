"""Cliente só de leitura para a API de gestão do Wazuh.

Regras: apenas pedidos GET; a conta deve ser de leitura (RBAC); TLS verificado com a CA indicada
(sem CA, a ligação é recusada, salvo WAZUH_API_INSECURE_TLS=true, que fica registado); sem
redirecionamentos; o token nunca é devolvido; erros são genéricos.
"""
import time
from datetime import datetime, timezone
from urllib.parse import urlsplit

import requests

from ..config import settings

TOKEN_TTL_SECONDS = 600
TIMEOUT = (4, 15)
CORE_COMPONENTS = {"wazuh-remoted", "wazuh-analysisd", "wazuh-db", "wazuh-modulesd", "wazuh-apid",
                   "wazuh-logcollector", "wazuh-syscheckd"}


class WazuhApiUnavailable(Exception):
    pass


_token = {"value": None, "at": 0.0}


def configured() -> bool:
    return bool(settings.WAZUH_API_URL and settings.WAZUH_API_USER and settings.WAZUH_API_PASSWORD)


def _verify():
    if settings.WAZUH_API_CA:
        return settings.WAZUH_API_CA
    if settings.WAZUH_API_INSECURE_TLS:
        return False
    raise WazuhApiUnavailable("Defina WAZUH_API_CA com o certificado da CA da API.")


def _base() -> str:
    parts = urlsplit(settings.WAZUH_API_URL)
    if parts.scheme != "https" or not parts.hostname or parts.path not in ("", "/") or parts.query or parts.username:
        raise WazuhApiUnavailable("WAZUH_API_URL inválido.")
    return f"https://{parts.netloc}"


def _session():
    session = requests.Session()
    session.trust_env = False
    return session


def _authenticate(session) -> str:
    now = time.monotonic()
    if _token["value"] and now - _token["at"] < TOKEN_TTL_SECONDS:
        return _token["value"]
    try:
        response = session.post(_base() + "/security/user/authenticate", auth=(settings.WAZUH_API_USER,
                                settings.WAZUH_API_PASSWORD), verify=_verify(), timeout=TIMEOUT,
                                allow_redirects=False)
        if response.status_code != 200:
            raise WazuhApiUnavailable("Autenticação na API do Wazuh recusada.")
        token = response.json()["data"]["token"]
    except requests.exceptions.SSLError:
        raise WazuhApiUnavailable("Certificado TLS do Wazuh não validado. Configure a CA correta; a verificação TLS permanece obrigatória.") from None
    except requests.exceptions.ConnectionError:
        raise WazuhApiUnavailable("Não foi possível estabelecer ligação à API do Wazuh.") from None
    except (requests.RequestException, KeyError, ValueError, TypeError):
        raise WazuhApiUnavailable("Não foi possível autenticar na API do Wazuh.") from None
    _token.update(value=token, at=now)
    return token


def _get(path: str, params=None):
    _verify()
    session = _session()
    try:
        token = _authenticate(session)
        response = session.get(_base() + path, headers={"Authorization": f"Bearer {token}"},
                               params=params, verify=_verify(), timeout=TIMEOUT, allow_redirects=False)
        if response.status_code == 401:
            _token.update(value=None, at=0.0)
            raise WazuhApiUnavailable("Sessão da API do Wazuh expirou; tente novamente.")
        if response.status_code != 200:
            raise WazuhApiUnavailable("A API do Wazuh não devolveu a informação pedida.")
        return response.json().get("data", {})
    except (requests.RequestException, ValueError, KeyError, TypeError):
        raise WazuhApiUnavailable("Não foi possível consultar a API do Wazuh.") from None
    finally:
        session.close()


STATUS_MAP = {"active": "active", "disconnected": "disconnected", "never_connected": "never_connected",
              "pending": "pending"}


def snapshot() -> dict:
    if not configured():
        raise WazuhApiUnavailable("API do Wazuh não configurada.")
    summary = _get("/agents/summary/status")
    counts = {key: int(summary.get(key, 0)) for key in ("active", "disconnected", "never_connected", "pending")}
    agents_data = _get("/agents", params={"limit": 500, "select": "id,name,status,version,lastKeepAlive,group"})
    agents = []
    for item in agents_data.get("affected_items", []):
        if str(item.get("id")) == "000":
            continue
        agents.append({"id": str(item.get("id")), "name": str(item.get("name", ""))[:120],
                       "status": STATUS_MAP.get(item.get("status"), "unknown"),
                       "last_keepalive": item.get("lastKeepAlive")})
    counts["unknown"] = max(0, len(agents) - sum(counts.values()))
    processes = _get("/manager/status").get("affected_items", [{}])[0]
    running = {name for name, state in processes.items() if state == "running"}
    core_not_running = sorted(name for name in CORE_COMPONENTS if name not in running)
    info = _get("/manager/info").get("affected_items", [{}])[0]
    observed = datetime.now(timezone.utc).isoformat()
    return {"available": True, "source": "Wazuh API (leitura)", "classification": "internal",
            "external_delegation": False, "observed_at": observed, "agents": agents,
            "agent_counts": counts,
            "manager": {"core_running": not core_not_running, "core_not_running": core_not_running,
                        "other_not_running": [], "version": info.get("version", "")},
            "alerts_evaluated": False, "vulnerabilities_evaluated": False}
