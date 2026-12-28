"""Network discovery tools - list active hosts on the local network."""
import ipaddress
import json
import subprocess
from datetime import datetime, timezone
from typing import Optional

from ..config import settings


class NetworkUnavailable(Exception):
    pass


def _run_command(cmd: list[str], timeout: int = 10) -> str:
    """Run a command and return stdout. Raises NetworkUnavailable on error."""
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False
        )
        if result.returncode != 0 and not result.stdout:
            raise NetworkUnavailable(f"Command failed: {result.stderr}")
        return result.stdout
    except subprocess.TimeoutExpired:
        raise NetworkUnavailable("Command timed out")
    except Exception as e:
        raise NetworkUnavailable(f"Command execution failed: {type(e).__name__}")


def _parse_arp_entries(arp_output: str) -> list[dict]:
    """Parse ARP table output into structured entries."""
    entries = []
    for line in arp_output.strip().split("\n"):
        if not line or "incomplete" in line.lower():
            continue
        parts = line.split()
        if len(parts) >= 4:
            ip = parts[0]
            mac = parts[1] if len(parts) > 1 else "unknown"
            interface = parts[-1] if len(parts) > 2 else "unknown"
            
            # Validate IP
            try:
                ipaddress.ip_address(ip)
                entries.append({
                    "ip": ip,
                    "mac": mac,
                    "interface": interface,
                    "type": "arp"
                })
            except ValueError:
                continue
    return entries


def _get_wazuh_agents() -> list[dict]:
    """Get active Wazuh agents as known hosts."""
    if not settings.WAZUH_ENABLED:
        return []
    
    try:
        from ..recon import wazuh
        snapshot = wazuh.snapshot()
        if not snapshot.get("available"):
            return []
        
        agents = []
        for agent in snapshot.get("agents", []):
            if agent.get("status") == "active":
                # Extract IP from agent name or use placeholder
                agents.append({
                    "ip": agent.get("ip", "unknown"),
                    "name": agent.get("name", "unknown"),
                    "version": agent.get("version", "unknown"),
                    "last_keepalive": agent.get("last_keepalive"),
                    "type": "wazuh_agent"
                })
        return agents
    except Exception:
        return []


def _get_docker_hosts() -> list[dict]:
    """Get known Docker hosts from configuration."""
    # These are hardcoded based on our infrastructure
    return [
        {
            "ip": settings.LAB_HOST_APPS,
            "name": "vm102-debian",
            "role": "Lab VM (Docker host)",
            "type": "docker_host"
        },
        {
            "ip": settings.LAB_HOST_SERVER2,
            "name": "servidor-2",
            "role": "Edge server (Docker host)",
            "type": "docker_host"
        }
    ]


def network_hosts():
    """List all known active hosts on the local network.
    
    Combines multiple sources:
    - ARP table (recently seen hosts)
    - Wazuh agents (monitored hosts)
    - Known Docker hosts (infrastructure)
    """
    hosts = {}
    
    # 1. ARP table (recent network activity)
    try:
        arp_output = _run_command(["arp", "-a"])
        arp_entries = _parse_arp_entries(arp_output)
        for entry in arp_entries:
            ip = entry["ip"]
            if ip not in hosts:
                hosts[ip] = entry
            else:
                # Merge information
                hosts[ip].update({k: v for k, v in entry.items() if v != "unknown"})
    except NetworkUnavailable:
        pass
    
    # 2. Wazuh agents (monitored hosts)
    wazuh_agents = _get_wazuh_agents()
    for agent in wazuh_agents:
        ip = agent.get("ip")
        if ip and ip != "unknown":
            if ip not in hosts:
                hosts[ip] = agent
            else:
                hosts[ip]["wazuh_agent"] = agent.get("name")
                hosts[ip]["wazuh_version"] = agent.get("version")
    
    # 3. Known Docker hosts (infrastructure)
    docker_hosts = _get_docker_hosts()
    for host in docker_hosts:
        ip = host["ip"]
        if ip not in hosts:
            hosts[ip] = host
        else:
            hosts[ip]["docker_host"] = True
            hosts[ip]["role"] = host.get("role")
    
    # Convert to sorted list
    host_list = sorted(hosts.values(), key=lambda h: h.get("ip", ""))
    
    # Add metadata
    observed_at = datetime.now(timezone.utc).isoformat()
    
    return {
        "available": True,
        "source": "Multi-source (ARP + Wazuh + Config)",
        "classification": "internal",
        "external_delegation": False,
        "observed_at": observed_at,
        "total_hosts": len(host_list),
        "hosts": host_list
    }
