"""Infrastructure tools - Docker containers, services, and resources."""
import json
import subprocess
from datetime import datetime, timezone
from typing import Optional

from ..config import settings


class InfraUnavailable(Exception):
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
            raise InfraUnavailable(f"Command failed: {result.stderr}")
        return result.stdout
    except subprocess.TimeoutExpired:
        raise InfraUnavailable("Command timed out")
    except Exception as e:
        raise InfraUnavailable(f"Command execution failed: {type(e).__name__}")


def _parse_docker_ps(output: str) -> list[dict]:
    """Parse docker ps output into structured containers."""
    containers = []
    lines = output.strip().split("\n")
    
    if len(lines) < 2:
        return containers
    
    # Skip header
    for line in lines[1:]:
        if not line.strip():
            continue
        
        # Docker ps format: CONTAINER ID, IMAGE, COMMAND, CREATED, STATUS, PORTS, NAMES
        # Using custom format to make parsing easier
        parts = line.split("|")
        if len(parts) >= 6:
            containers.append({
                "id": parts[0].strip()[:12],
                "name": parts[1].strip(),
                "image": parts[2].strip(),
                "status": parts[3].strip(),
                "ports": parts[4].strip(),
                "created": parts[5].strip()
            })
    
    return containers


def _get_local_containers() -> list[dict]:
    """Get Docker containers from local Docker daemon."""
    try:
        # Use custom format for easier parsing
        cmd = [
            "docker", "ps", "--format",
            "{{.ID}}|{{.Names}}|{{.Image}}|{{.Status}}|{{.Ports}}|{{.CreatedAt}}"
        ]
        output = _run_command(cmd)
        containers = _parse_docker_ps(output)
        
        # Add host information
        for container in containers:
            container["host"] = "localhost"
            container["host_ip"] = "127.0.0.1"
        
        return containers
    except InfraUnavailable:
        return []
    except Exception:
        return []


def infra_containers():
    """List all Docker containers on known hosts.
    
    Currently queries local Docker daemon.
    Future: Query remote hosts via SSH/API.
    """
    all_containers = []
    
    # 1. Local Docker containers
    local_containers = _get_local_containers()
    all_containers.extend(local_containers)
    
    # Add metadata
    observed_at = datetime.now(timezone.utc).isoformat()
    
    # Calculate statistics
    running = sum(1 for c in all_containers if "up" in c.get("status", "").lower())
    stopped = sum(1 for c in all_containers if "exited" in c.get("status", "").lower())
    
    return {
        "available": True,
        "source": "Docker API (local)",
        "classification": "internal",
        "external_delegation": False,
        "observed_at": observed_at,
        "total_containers": len(all_containers),
        "running": running,
        "stopped": stopped,
        "containers": all_containers
    }


def infra_services():
    """List systemd services on the local host.
    
    Shows active, inactive, and failed services.
    """
    try:
        cmd = ["systemctl", "list-units", "--type=service", "--all", "--no-pager", "--plain"]
        output = _run_command(cmd)
        
        services = []
        lines = output.strip().split("\n")
        
        # Skip header lines
        for line in lines:
            if not line.strip() or line.startswith("UNIT") or line.startswith("LOAD"):
                continue
            
            parts = line.split()
            if len(parts) >= 4:
                service_name = parts[0]
                if service_name.endswith(".service"):
                    services.append({
                        "name": service_name.replace(".service", ""),
                        "load": parts[1] if len(parts) > 1 else "unknown",
                        "active": parts[2] if len(parts) > 2 else "unknown",
                        "status": parts[3] if len(parts) > 3 else "unknown",
                        "description": " ".join(parts[4:]) if len(parts) > 4 else ""
                    })
        
        observed_at = datetime.now(timezone.utc).isoformat()
        
        # Calculate statistics
        active = sum(1 for s in services if s.get("active") == "active")
        failed = sum(1 for s in services if s.get("active") == "failed")
        
        return {
            "available": True,
            "source": "systemctl",
            "classification": "internal",
            "external_delegation": False,
            "observed_at": observed_at,
            "total_services": len(services),
            "active": active,
            "failed": failed,
            "services": services[:50]  # Limit to 50 most relevant
        }
    except InfraUnavailable:
        return {
            "available": False,
            "error": "systemctl not available (not Linux or no systemd)"
        }
    except Exception as e:
        return {
            "available": False,
            "error": f"Query failed: {type(e).__name__}"
        }


def infra_resources():
    """Get resource usage (CPU, RAM, disk) for the local host."""
    import shutil
    import os
    
    try:
        # CPU usage (simplified - just logical CPUs)
        cpu_count = os.cpu_count() or 0
        
        # Memory usage (platform-specific)
        memory_info = {}
        try:
            import psutil
            mem = psutil.virtual_memory()
            memory_info = {
                "total_bytes": mem.total,
                "available_bytes": mem.available,
                "used_bytes": mem.used,
                "percent": mem.percent
            }
        except ImportError:
            # Fallback for systems without psutil
            memory_info = {"available": False, "error": "psutil not installed"}
        
        # Disk usage
        disk_usage = shutil.disk_usage("/")
        
        observed_at = datetime.now(timezone.utc).isoformat()
        
        return {
            "available": True,
            "source": "os + psutil + shutil",
            "classification": "internal",
            "external_delegation": False,
            "observed_at": observed_at,
            "cpu": {
                "logical_count": cpu_count
            },
            "memory": memory_info,
            "disk": {
                "total_bytes": disk_usage.total,
                "used_bytes": disk_usage.used,
                "free_bytes": disk_usage.free,
                "percent": round((disk_usage.used / disk_usage.total) * 100, 2)
            }
        }
    except Exception as e:
        return {
            "available": False,
            "error": f"Resource query failed: {type(e).__name__}"
        }
