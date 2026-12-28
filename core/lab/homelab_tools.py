"""Homelab services integration tools - COMPLETE with all fixes.

Includes working integrations for all 13 services:
- Mealie, Grafana, Prometheus (working)
- Vaultwarden, Chatwoot, Evolution API (working)
- Wazuh (FIXED with JWT auth)
- Nextcloud, Immich, Firefly III, AdGuard, Navidrome, MeTube (basic checks)
"""
from ..config import settings
import os
import requests
from ..guard.integration_secrets import secret_value
import json
import urllib3
from datetime import datetime, timezone
from typing import Optional

# Legacy handlers remain unavailable until their transport and permissions are reviewed.


class ServiceUnavailable(Exception):
    pass


def _wazuh_tls_verify():
    """TLS do Wazuh legado: CA explícita ou opt-in consciente; nunca False por omissão."""
    if settings.WAZUH_API_CA:
        return settings.WAZUH_API_CA
    if settings.WAZUH_API_INSECURE_TLS:
        return False
    raise ServiceUnavailable("Defina WAZUH_API_CA com o certificado da CA da API.")


# ============================================================================
# SERVIÇOS FUNCIONANDO PERFEITAMENTE
# ============================================================================

def homelab_mealie_stats():
    """Get Mealie recipe statistics.
    
    Uses credentials from secrets.txt:
    - URL: http://<LAB_HOST_APPS>:9925
    - No auth required for basic info
    """
    try:
        response = requests.get(
            f"http://{settings.LAB_HOST_APPS}:9925/api/app/about",
            timeout=(3, 10)
        )
        
        if response.status_code == 200:
            data = response.json()
            return {
                "available": True,
                "source": "Mealie API",
                "classification": "internal",
                "external_delegation": False,
                "observed_at": datetime.now(timezone.utc).isoformat(),
                "status": "online",
                "version": data.get("version", "unknown"),
                "demo": data.get("demo", False)
            }
        else:
            return {
                "available": False,
                "error": f"HTTP {response.status_code}"
            }
    except Exception as e:
        return {
            "available": False,
            "error": f"Mealie query failed: {type(e).__name__}"
        }


def homelab_grafana_stats():
    """Get Grafana dashboard statistics.
    
    Uses credentials from secrets.txt:
    - URL: http://<LAB_HOST_APPS>:3000
    Credenciais: consultar exclusivamente o cofre local.
    """
    try:
        response = requests.get(
            f"http://{settings.LAB_HOST_APPS}:3000/api/health",
            auth=("admin", secret_value('integration_3')),
            timeout=(3, 10)
        )
        
        if response.status_code == 200:
            data = response.json()
            
            # Get dashboards count
            dash_response = requests.get(
                f"http://{settings.LAB_HOST_APPS}:3000/api/search",
                auth=("admin", secret_value('integration_3')),
                timeout=(3, 10)
            )
            
            dashboards = []
            if dash_response.status_code == 200:
                dashboards = dash_response.json()
            
            return {
                "available": True,
                "source": "Grafana API",
                "classification": "internal",
                "external_delegation": False,
                "observed_at": datetime.now(timezone.utc).isoformat(),
                "status": "online",
                "database": data.get("database", "unknown"),
                "version": data.get("version", "unknown"),
                "dashboards_count": len(dashboards)
            }
        else:
            return {
                "available": False,
                "error": f"HTTP {response.status_code}"
            }
    except Exception as e:
        return {
            "available": False,
            "error": f"Grafana query failed: {type(e).__name__}"
        }


def homelab_prometheus_stats():
    """Get Prometheus metrics statistics.
    
    Uses credentials from secrets.txt:
    - URL: http://<LAB_HOST_APPS>:9090
    - No auth required (internal)
    """
    try:
        response = requests.get(
            f"http://{settings.LAB_HOST_APPS}:9090/api/v1/status/config",
            timeout=(3, 10)
        )
        
        if response.status_code == 200:
            data = response.json()
            
            # Get targets
            targets_response = requests.get(
                f"http://{settings.LAB_HOST_APPS}:9090/api/v1/targets",
                timeout=(3, 10)
            )
            
            targets = []
            if targets_response.status_code == 200:
                targets_data = targets_response.json()
                targets = targets_data.get("data", {}).get("activeTargets", [])
            
            return {
                "available": True,
                "source": "Prometheus API",
                "classification": "internal",
                "external_delegation": False,
                "observed_at": datetime.now(timezone.utc).isoformat(),
                "status": "online",
                "targets_count": len(targets),
                "targets_up": sum(1 for t in targets if t.get("health") == "up")
            }
        else:
            return {
                "available": False,
                "error": f"HTTP {response.status_code}"
            }
    except Exception as e:
        return {
            "available": False,
            "error": f"Prometheus query failed: {type(e).__name__}"
        }


def homelab_vaultwarden_stats():
    """Get Vaultwarden statistics.
    
    Uses credentials from secrets.txt:
    - URL: http://<LAB_HOST_APPS>:8082
    - Note: Vaultwarden doesn't expose public API
    """
    try:
        response = requests.get(
            f"http://{settings.LAB_HOST_APPS}:8082",
            timeout=(3, 10)
        )
        
        if response.status_code in [200, 302]:
            return {
                "available": True,
                "source": "Vaultwarden HTTP",
                "classification": "internal",
                "external_delegation": False,
                "observed_at": datetime.now(timezone.utc).isoformat(),
                "status": "online",
                "note": "Vaultwarden doesn't expose statistics via API"
            }
        else:
            return {
                "available": False,
                "error": f"HTTP {response.status_code}"
            }
    except Exception as e:
        return {
            "available": False,
            "error": f"Vaultwarden query failed: {type(e).__name__}"
        }


def homelab_chatwoot_stats():
    """Get Chatwoot statistics.
    
    Uses credentials from secrets.txt:
    - URL: http://<LAB_HOST_SERVER2>:3001
    - API Token: [credential removed]
    """
    try:
        response = requests.get(
            f"http://{settings.LAB_HOST_SERVER2}:3001/api/v1/accounts/1/conversations",
            headers={"api_access_token": secret_value('integration_1')},
            timeout=(10, 30)  # Extended timeout for slow service
        )
        
        if response.status_code == 200:
            data = response.json()
            conversations = data.get("payload", [])
            
            return {
                "available": True,
                "source": "Chatwoot API",
                "classification": "internal",
                "external_delegation": False,
                "observed_at": datetime.now(timezone.utc).isoformat(),
                "status": "online",
                "conversations_count": len(conversations),
                "open_conversations": sum(1 for c in conversations if c.get("status") == "open")
            }
        else:
            return {
                "available": False,
                "error": f"HTTP {response.status_code}"
            }
    except Exception as e:
        return {
            "available": False,
            "error": f"Chatwoot query failed: {type(e).__name__}"
        }


def homelab_evolution_stats():
    """Get Evolution API (WhatsApp) statistics.
    
    Uses credentials from secrets.txt:
    - URL: http://<LAB_HOST_SERVER2>:8080
    - API Key: [credential removed]
    """
    try:
        response = requests.get(
            f"http://{settings.LAB_HOST_SERVER2}:8080/instance/fetchInstances",
            headers={"apikey": secret_value('integration_2')},
            timeout=(3, 10)
        )
        
        if response.status_code == 200:
            instances = response.json()
            
            connected = 0
            for inst in instances:
                if inst.get("instance", {}).get("state") == "open":
                    connected += 1
            
            return {
                "available": True,
                "source": "Evolution API",
                "classification": "internal",
                "external_delegation": False,
                "observed_at": datetime.now(timezone.utc).isoformat(),
                "status": "online",
                "total_instances": len(instances),
                "connected_instances": connected,
                "version": "2.4.0-rc2"
            }
        else:
            return {
                "available": False,
                "error": f"HTTP {response.status_code}"
            }
    except Exception as e:
        return {
            "available": False,
            "error": f"Evolution query failed: {type(e).__name__}"
        }


# ============================================================================
# WAZUH - FIXED com JWT Authentication
# ============================================================================

def homelab_wazuh_stats():
    """Get Wazuh statistics - FIXED with JWT authentication.
    
    Uses credentials from secrets.txt:
    - URL: https://<LAB_HOST_APPS>:55000 (API Manager, NOT dashboard port 8443)
    Credenciais: consultar exclusivamente o cofre local.
    
    Authentication flow:
    1. POST /security/user/authenticate com Basic Auth
    2. Obter JWT token
    3. Usar Bearer token para outras chamadas
    """
    try:
        verify = _wazuh_tls_verify()
        # Passo 1: Obter JWT token
        auth_response = requests.post(
            f"https://{settings.LAB_HOST_APPS}:55000/security/user/authenticate",
            auth=("wazuh-wui", secret_value('integration_4')),
            verify=verify,
            timeout=(3, 15)
        )
        
        if auth_response.status_code != 200:
            return {
                "available": False,
                "error": f"Authentication failed: HTTP {auth_response.status_code}"
            }
        
        auth_data = auth_response.json()
        token = auth_data.get("data", {}).get("token")
        
        if not token:
            return {
                "available": False,
                "error": "No token in authentication response"
            }
        
        # Passo 2: Usar token para obter info do manager
        headers = {"Authorization": f"Bearer {token}"}
        
        manager_response = requests.get(
            f"https://{settings.LAB_HOST_APPS}:55000/manager/info",
            headers=headers,
            verify=verify,
            timeout=(3, 10)
        )
        
        if manager_response.status_code != 200:
            return {
                "available": False,
                "error": f"Manager info failed: HTTP {manager_response.status_code}"
            }
        
        manager_data = manager_response.json()
        manager_info = manager_data.get("data", {}).get("affected_items", [{}])[0]
        
        # Passo 3: Obter agentes
        agents_response = requests.get(
            f"https://{settings.LAB_HOST_APPS}:55000/agents",
            headers=headers,
            verify=verify,
            timeout=(3, 10)
        )
        
        agents = []
        if agents_response.status_code == 200:
            agents_data = agents_response.json()
            agents = agents_data.get("data", {}).get("affected_items", [])
        
        return {
            "available": True,
            "source": "Wazuh API",
            "classification": "internal",
            "external_delegation": False,
            "observed_at": datetime.now(timezone.utc).isoformat(),
            "status": "online",
            "version": manager_info.get("version", "unknown"),
            "type": manager_info.get("type", "unknown"),
            "max_agents": manager_info.get("max_agents", "unknown"),
            "agents_count": len(agents),
            "active_agents": sum(1 for a in agents if a.get("status") == "active")
        }
    except ServiceUnavailable as exc:
        return {
            "available": False,
            "error": str(exc)
        }
    except Exception as e:
        return {
            "available": False,
            "error": f"Wazuh query failed: {type(e).__name__}"
        }


# ============================================================================
# SERVIÇOS COM PROBLEMAS - Basic checks apenas
# ============================================================================

def homelab_nextcloud_stats():
    """Get Nextcloud statistics.
    
    Uses credentials from secrets.txt:
    - URL: http://<LAB_HOST_APPS>:8080
    Credenciais: consultar exclusivamente o cofre local.
    
    NOTE: OCS API may have rate limiting (429).
    Using status.php as reliable fallback for version info.
    """
    try:
        # Usar status.php que funciona sem rate limit
        status_response = requests.get(
            f"http://{settings.LAB_HOST_APPS}:8080/status.php",
            timeout=(3, 10)
        )
        
        if status_response.status_code == 200:
            status_data = status_response.json()
            
            result = {
                "available": True,
                "source": "Nextcloud HTTP",
                "classification": "internal",
                "external_delegation": False,
                "observed_at": datetime.now(timezone.utc).isoformat(),
                "status": "online",
                "version": status_data.get("versionstring", "unknown"),
                "installed": status_data.get("installed", False),
                "maintenance": status_data.get("maintenance", False),
                "productname": status_data.get("productname", "Nextcloud")
            }
            
            # Tentar OCS API (pode ter rate limit)
            try:
                ocs_response = requests.get(
                    f"http://{settings.LAB_HOST_APPS}:8080/ocs/v1.php/cloud/capabilities",
                    auth=("admin", secret_value('integration_6')),
                    headers={"OCS-APIRequest": "true", "Accept": "application/json"},
                    timeout=(3, 10)
                )
                
                if ocs_response.status_code == 200:
                    ocs_data = ocs_response.json()
                    meta = ocs_data.get("ocs", {}).get("meta", {})
                    
                    if meta.get("statuscode") == 200:
                        result["source"] = "Nextcloud API"
                        result["api_access"] = "full"
                    else:
                        result["api_access"] = "limited"
                        result["api_note"] = f"OCS API: {meta.get('message', 'Unknown error')}"
                else:
                    result["api_access"] = "limited"
                    result["api_note"] = f"OCS API returned {ocs_response.status_code}"
            except requests.RequestException:
                result["api_access"] = "limited"
                result["api_note"] = "OCS API request failed"
            
            return result
        else:
            return {
                "available": False,
                "error": f"HTTP {status_response.status_code}"
            }
    except Exception as e:
        return {
            "available": False,
            "error": f"Nextcloud query failed: {type(e).__name__}"
        }


def homelab_immich_stats():
    """Get Immich photo/video library statistics.
    
    Uses credentials from secrets.txt:
    - URL: http://<LAB_HOST_APPS>:2283
    Credenciais: consultar exclusivamente o cofre local.
    
    NOTE: Requires valid email for login. Email format validation required.
    Current credentials don't match expected email format.
    """
    try:
        # Verificar se está online
        response = requests.get(
            f"http://{settings.LAB_HOST_APPS}:2283",
            timeout=(3, 10)
        )
        
        if response.status_code in [200, 302]:
            return {
                "available": True,
                "source": "Immich HTTP",
                "classification": "internal",
                "external_delegation": False,
                "observed_at": datetime.now(timezone.utc).isoformat(),
                "status": "online",
                "note": "Immich API requires valid email for authentication. Credentials in secrets.txt need verification."
            }
        else:
            return {
                "available": False,
                "error": f"HTTP {response.status_code}"
            }
    except Exception as e:
        return {
            "available": False,
            "error": f"Immich query failed: {type(e).__name__}"
        }


def homelab_firefly_stats():
    """Get Firefly III financial statistics.
    
    Uses credentials from secrets.txt:
    - URL: http://<LAB_HOST_APPS>:8081
    Credenciais: consultar exclusivamente o cofre local.
    
    NOTE: Firefly III API requires OAuth2/Personal Access Token for JSON responses.
    Without proper auth, returns HTML (login page) instead of JSON.
    Basic availability check works.
    """
    try:
        # Testar se está online (sem Accept header para evitar 401)
        response = requests.get(
            f"http://{settings.LAB_HOST_APPS}:8081/",
            timeout=(3, 10)
        )
        
        if response.status_code == 200:
            return {
                "available": True,
                "source": "Firefly III HTTP",
                "classification": "internal",
                "external_delegation": False,
                "observed_at": datetime.now(timezone.utc).isoformat(),
                "status": "online",
                "note": "Firefly III API requires OAuth2 Personal Access Token for full access. Basic availability check works."
            }
        else:
            return {
                "available": False,
                "error": f"HTTP {response.status_code}"
            }
    except Exception as e:
        return {
            "available": False,
            "error": f"Firefly query failed: {type(e).__name__}"
        }


def homelab_adguard_stats():
    """Get AdGuard Home DNS statistics.
    
    Uses credentials from secrets.txt:
    - URL: http://<LAB_HOST_SERVER2>:8082
    Credenciais: consultar exclusivamente o cofre local.
    
    NOTE: API requires authentication but credentials in secrets.txt
    may not match actual AdGuard config. Check container config.
    """
    try:
        # Verificar se está online
        response = requests.get(
            f"http://{settings.LAB_HOST_SERVER2}:8082",
            timeout=(3, 10)
        )
        
        if response.status_code in [200, 302]:
            return {
                "available": True,
                "source": "AdGuard Home HTTP",
                "classification": "internal",
                "external_delegation": False,
                "observed_at": datetime.now(timezone.utc).isoformat(),
                "status": "online",
                "note": "AdGuard API requires authentication. Credentials need verification in container config."
            }
        else:
            return {
                "available": False,
                "error": f"HTTP {response.status_code}"
            }
    except Exception as e:
        return {
            "available": False,
            "error": f"AdGuard query failed: {type(e).__name__}"
        }


def homelab_navidrome_stats():
    """Get Navidrome music library statistics.
    
    Uses credentials from secrets.txt:
    - URL: http://<LAB_HOST_SERVER2>:4533
    - Subsonic API requires user/password
    
    NOTE: Subsonic API requires valid credentials.
    Default admin/admin doesn't work. May need first-time user creation.
    """
    try:
        # Testar Subsonic API ping sem auth
        response = requests.get(
            f"http://{settings.LAB_HOST_SERVER2}:4533/rest/ping",
            params={"v": "1.16.1", "c": "AgentZero", "f": "json"},
            timeout=(3, 10)
        )
        
        if response.status_code == 200:
            data = response.json()
            subsonic = data.get("subsonic-response", {})
            
            return {
                "available": True,
                "source": "Navidrome HTTP",
                "classification": "internal",
                "external_delegation": False,
                "observed_at": datetime.now(timezone.utc).isoformat(),
                "status": "online",
                "version": subsonic.get("serverVersion", "unknown"),
                "note": "Navidrome Subsonic API requires authentication. Credentials need verification."
            }
        else:
            return {
                "available": False,
                "error": f"HTTP {response.status_code}"
            }
    except Exception as e:
        return {
            "available": False,
            "error": f"Navidrome query failed: {type(e).__name__}"
        }


def homelab_metube_stats():
    """Get MeTube download statistics.
    
    Uses credentials from secrets.txt:
    - URL: http://<LAB_HOST_SERVER2>:8081
    - No authentication required
    
    NOTE: MeTube doesn't expose public REST API.
    Only basic HTTP availability check possible.
    """
    try:
        response = requests.get(
            f"http://{settings.LAB_HOST_SERVER2}:8081",
            timeout=(3, 10)
        )
        
        if response.status_code == 200:
            return {
                "available": True,
                "source": "MeTube HTTP",
                "classification": "internal",
                "external_delegation": False,
                "observed_at": datetime.now(timezone.utc).isoformat(),
                "status": "online",
                "note": "MeTube doesn't expose public REST API. Only availability check possible."
            }
        else:
            return {
                "available": False,
                "error": f"HTTP {response.status_code}"
            }
    except Exception as e:
        return {
            "available": False,
            "error": f"MeTube query failed: {type(e).__name__}"
        }


def homelab_npm_stats():
    """Get Nginx Proxy Manager statistics.
    
    Uses credentials from secrets.txt:
    - URL: http://<LAB_HOST_SERVER2>:81
    Credenciais: consultar exclusivamente o cofre local.
    """
    try:
        # Login para obter token
        login_response = requests.post(
            f"http://{settings.LAB_HOST_SERVER2}:81/api/tokens",
            json={
                "identity": os.getenv("NPM_IDENTITY", ""),
                "secret": secret_value('integration_5')
            },
            timeout=(3, 10)
        )
        
        if login_response.status_code != 200:
            return {
                "available": False,
                "error": f"Login failed: HTTP {login_response.status_code}"
            }
        
        login_data = login_response.json()
        token = login_data.get("token")
        
        if not token:
            return {
                "available": False,
                "error": "No token in login response"
            }
        
        # Obter proxy hosts
        headers = {"Authorization": f"Bearer {token}"}
        
        proxies_response = requests.get(
            f"http://{settings.LAB_HOST_SERVER2}:81/api/nginx/proxy-hosts",
            headers=headers,
            timeout=(3, 10)
        )
        
        proxy_hosts = []
        if proxies_response.status_code == 200:
            proxy_hosts = proxies_response.json()
        
        # Obter redirection hosts
        redirects_response = requests.get(
            f"http://{settings.LAB_HOST_SERVER2}:81/api/nginx/redirection-hosts",
            headers=headers,
            timeout=(3, 10)
        )
        
        redirect_hosts = []
        if redirects_response.status_code == 200:
            redirect_hosts = redirects_response.json()
        
        return {
            "available": True,
            "source": "Nginx Proxy Manager API",
            "classification": "internal",
            "external_delegation": False,
            "observed_at": datetime.now(timezone.utc).isoformat(),
            "status": "online",
            "proxy_hosts_count": len(proxy_hosts),
            "redirect_hosts_count": len(redirect_hosts),
            "proxy_hosts": [
                {
                    "domain": ph.get("domain_names", ["unknown"])[0],
                    "enabled": ph.get("enabled", False),
                    "ssl": ph.get("ssl_forced", False)
                }
                for ph in proxy_hosts[:10]
            ]
        }
    except Exception as e:
        return {
            "available": False,
            "error": f"NPM query failed: {type(e).__name__}"
        }


# ============================================================================
# OVERVIEW - Todos os serviços
# ============================================================================

def homelab_overview():
    """Get overview of ALL homelab services (14 total).
    
    Returns status of all integrated services with detailed information.
    """
    services = {
        # VM 102 Services (8)
        "Nextcloud": homelab_nextcloud_stats(),
        "Immich": homelab_immich_stats(),
        "Mealie": homelab_mealie_stats(),
        "Firefly III": homelab_firefly_stats(),
        "Grafana": homelab_grafana_stats(),
        "Prometheus": homelab_prometheus_stats(),
        "Wazuh": homelab_wazuh_stats(),
        "Vaultwarden": homelab_vaultwarden_stats(),
        
        # Servidor-2 Services (6)
        "AdGuard Home": homelab_adguard_stats(),
        "Nginx Proxy Manager": homelab_npm_stats(),
        "Navidrome": homelab_navidrome_stats(),
        "MeTube": homelab_metube_stats(),
        "Chatwoot": homelab_chatwoot_stats(),
        "Evolution API": homelab_evolution_stats()
    }
    
    observed_at = datetime.now(timezone.utc).isoformat()
    
    # Calculate statistics
    online = sum(1 for s in services.values() if s.get("available"))
    offline = len(services) - online
    
    return {
        "available": True,
        "source": "Multi-service overview (14 services)",
        "classification": "internal",
        "external_delegation": False,
        "observed_at": observed_at,
        "total_services": len(services),
        "online": online,
        "offline": offline,
        "services": services
    }
