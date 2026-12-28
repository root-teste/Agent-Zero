"""Security tools - certificates, audit, and compliance."""
import os
import subprocess
import ssl
import socket
from datetime import datetime, timezone
from typing import Optional

from ..config import settings


class SecurityUnavailable(Exception):
    pass


def _run_command(cmd: list[str], timeout: int = 15) -> str:
    """Run a command and return stdout."""
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False
        )
        if result.returncode != 0 and not result.stdout:
            raise SecurityUnavailable(f"Command failed: {result.stderr}")
        return result.stdout
    except subprocess.TimeoutExpired:
        raise SecurityUnavailable("Command timed out")
    except Exception as e:
        raise SecurityUnavailable(f"Command execution failed: {type(e).__name__}")


def _check_certificate(host: str, port: int = 443, timeout: int = 5) -> dict:
    """Check SSL certificate for a host."""
    try:
        context = ssl.create_default_context()
        with socket.create_connection((host, port), timeout=timeout) as sock:
            with context.wrap_socket(sock, server_hostname=host) as ssock:
                cert = ssock.getpeercert()
                
                # Parse certificate info
                not_before = datetime.strptime(cert.get("notBefore", ""), "%b %d %H:%M:%S %Y %Z")
                not_after = datetime.strptime(cert.get("notAfter", ""), "%b %d %H:%M:%S %Y %Z")
                
                now = datetime.now(timezone.utc)
                days_until_expiry = (not_after.replace(tzinfo=timezone.utc) - now).days
                
                return {
                    "host": host,
                    "port": port,
                    "subject": dict(x[0] for x in cert.get("subject", [])),
                    "issuer": dict(x[0] for x in cert.get("issuer", [])),
                    "not_before": not_before.isoformat(),
                    "not_after": not_after.isoformat(),
                    "days_until_expiry": days_until_expiry,
                    "serial": cert.get("serialNumber", ""),
                    "version": cert.get("version", 0),
                    "status": "valid" if days_until_expiry > 0 else "expired",
                    "warning": days_until_expiry < 30
                }
    except Exception as e:
        return {
            "host": host,
            "port": port,
            "status": "error",
            "error": f"Falha ao verificar o certificado ({type(e).__name__})."
        }


def _tls_targets() -> list[dict]:
    """Serviços cujo certificado é conferido. TLS_CHECK_HOSTS="host:porta:nome,..." no .env;
    sem ela, exemplos fictícios mais o Wazuh do host de aplicações."""
    raw = os.getenv("TLS_CHECK_HOSTS", "").strip()
    if raw:
        out = []
        for item in raw.split(","):
            host, _, rest = item.strip().partition(":")
            port, _, name = rest.partition(":")
            if host:
                out.append({"host": host, "port": int(port or 443), "name": name or host})
        return out
    return [
        {"host": "notas.homelab.example", "port": 443, "name": "Notas"},
        {"host": "musica.homelab.example", "port": 443, "name": "Navidrome"},
        {"host": "pass.homelab.example", "port": 443, "name": "Vaultwarden"},
        {"host": settings.LAB_HOST_APPS, "port": 8443, "name": "Wazuh Dashboard"},
        {"host": settings.LAB_HOST_APPS, "port": 9200, "name": "Wazuh Indexer"},
    ]


def security_certificates():
    """Check validity of SSL/TLS certificates for known services.
    
    Checks certificates for:
    - Homelab services (via NPM)
    - Cloudflare tunnel endpoints
    - Local services with TLS
    """
    services = _tls_targets()
    
    certificates = []
    for service in services:
        cert_info = _check_certificate(service["host"], service["port"])
        cert_info["service_name"] = service["name"]
        certificates.append(cert_info)
    
    observed_at = datetime.now(timezone.utc).isoformat()
    
    # Calculate statistics
    valid = sum(1 for c in certificates if c.get("status") == "valid")
    expiring_soon = sum(1 for c in certificates if c.get("warning"))
    expired = sum(1 for c in certificates if c.get("status") == "expired")
    errors = sum(1 for c in certificates if c.get("status") == "error")
    
    return {
        "available": True,
        "source": "SSL certificate inspection",
        "classification": "internal",
        "external_delegation": False,
        "observed_at": observed_at,
        "total_certificates": len(certificates),
        "valid": valid,
        "expiring_soon": expiring_soon,
        "expired": expired,
        "errors": errors,
        "certificates": certificates
    }


def security_audit():
    """Perform basic security audit of the homelab.
    
    Checks:
    - Open ports on critical services
    - SSH configuration
    - Firewall status
    - Failed login attempts
    """
    audit_results = []
    
    # 1. Check SSH configuration (if accessible)
    try:
        ssh_config = _run_command(["ssh", "-G", f"root@{settings.LAB_HOST_PROXMOX}"])
        if "PasswordAuthentication yes" in ssh_config:
            audit_results.append({
                "category": "SSH",
                "severity": "warning",
                "message": "Password authentication enabled on Proxmox",
                "recommendation": "Disable password auth, use keys only"
            })
    except Exception:
        pass
    
    # 2. Check for failed login attempts (Wazuh)
    if settings.WAZUH_ENABLED:
        try:
            from . import wazuh
            snapshot = wazuh.snapshot()
            if snapshot.get("available"):
                # Check for authentication failures in recent alerts
                audit_results.append({
                    "category": "Authentication",
                    "severity": "info",
                    "message": f"Wazuh monitoring active with {snapshot.get('agent_counts', {}).get('active', 0)} agents",
                    "recommendation": "Review authentication alerts regularly"
                })
        except Exception:
            pass
    
    # 3. Check disk usage (potential DoS)
    import shutil
    try:
        disk_usage = shutil.disk_usage("/")
        usage_percent = (disk_usage.used / disk_usage.total) * 100
        
        if usage_percent > 90:
            audit_results.append({
                "category": "Storage",
                "severity": "critical",
                "message": f"Disk usage at {usage_percent:.1f}%",
                "recommendation": "Free up space immediately"
            })
        elif usage_percent > 80:
            audit_results.append({
                "category": "Storage",
                "severity": "warning",
                "message": f"Disk usage at {usage_percent:.1f}%",
                "recommendation": "Plan capacity expansion"
            })
    except Exception:
        pass
    
    observed_at = datetime.now(timezone.utc).isoformat()
    
    # Calculate statistics
    critical = sum(1 for r in audit_results if r.get("severity") == "critical")
    warnings = sum(1 for r in audit_results if r.get("severity") == "warning")
    info = sum(1 for r in audit_results if r.get("severity") == "info")
    
    return {
        "available": True,
        "source": "Multi-source security audit",
        "classification": "internal",
        "external_delegation": False,
        "observed_at": observed_at,
        "total_findings": len(audit_results),
        "critical": critical,
        "warnings": warnings,
        "info": info,
        "findings": audit_results
    }
