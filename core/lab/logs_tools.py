"""Log analysis tools - search and analyze system logs."""
import json
import subprocess
import re
from datetime import datetime, timezone, timedelta
from typing import Optional

from ..config import settings


class LogsUnavailable(Exception):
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
            raise LogsUnavailable(f"Command failed: {result.stderr}")
        return result.stdout
    except subprocess.TimeoutExpired:
        raise LogsUnavailable("Command timed out")
    except Exception as e:
        raise LogsUnavailable(f"Command execution failed: {type(e).__name__}")


def _parse_journalctl_errors(output: str) -> list[dict]:
    """Parse journalctl error output into structured errors."""
    errors = []
    
    for line in output.strip().split("\n"):
        if not line.strip():
            continue
        
        # Try to extract timestamp, service, and message
        # Format: "Mon YYYY HH:MM:SS hostname service[pid]: message"
        match = re.match(
            r'(\w+ \d+ \d+:\d+:\d+) (\S+) (\S+?)(?:\[\d+\])?: (.+)',
            line
        )
        
        if match:
            timestamp, hostname, service, message = match.groups()
            errors.append({
                "timestamp": timestamp,
                "hostname": hostname,
                "service": service,
                "message": message[:500],  # Truncate long messages
                "level": "error"
            })
        else:
            # Fallback: just store the line
            errors.append({
                "timestamp": "unknown",
                "hostname": "unknown",
                "service": "unknown",
                "message": line[:500],
                "level": "error"
            })
    
    return errors


def logs_errors():
    """Get critical errors from system logs (last 6 hours).
    
    Uses journalctl on Linux systems.
    Falls back to Docker logs on Windows.
    """
    import platform
    
    errors = []
    observed_at = datetime.now(timezone.utc).isoformat()
    
    # Try journalctl first (Linux)
    if platform.system() == "Linux":
        try:
            # Get errors from last 6 hours
            cmd = [
                "journalctl",
                "--priority=err",
                "--since=6 hours ago",
                "--no-pager",
                "--output=short"
            ]
            output = _run_command(cmd, timeout=20)
            errors = _parse_journalctl_errors(output)
            
            return {
                "available": True,
                "source": "journalctl (systemd)",
                "classification": "internal",
                "external_delegation": False,
                "observed_at": observed_at,
                "time_range": "last 6 hours",
                "total_errors": len(errors),
                "errors": errors[:100]  # Limit to 100 most recent
            }
        except LogsUnavailable:
            pass
    
    # Fallback: Docker logs (works on Windows and Linux)
    try:
        # Get logs from all running containers
        cmd = [
            "docker", "ps", "-q"
        ]
        container_ids = _run_command(cmd).strip().split("\n")
        
        for container_id in container_ids[:10]:  # Limit to 10 containers
            if not container_id:
                continue
            
            try:
                # Get last 50 lines of logs
                cmd = [
                    "docker", "logs",
                    "--tail=50",
                    "--timestamps",
                    container_id
                ]
                output = _run_command(cmd, timeout=10)
                
                # Look for ERROR, FATAL, CRITICAL in logs
                for line in output.split("\n"):
                    if any(keyword in line.upper() for keyword in ["ERROR", "FATAL", "CRITICAL", "EXCEPTION"]):
                        errors.append({
                            "timestamp": "unknown",
                            "hostname": "docker",
                            "service": f"container:{container_id[:12]}",
                            "message": line[:500],
                            "level": "error"
                        })
            except LogsUnavailable:
                continue
        
        return {
            "available": True,
            "source": "Docker logs",
            "classification": "internal",
            "external_delegation": False,
            "observed_at": observed_at,
            "time_range": "last 50 lines per container",
            "total_errors": len(errors),
            "errors": errors[:100]
        }
    except Exception:
        pass
    
    # Final fallback
    return {
        "available": False,
        "error": "No log source available (journalctl or Docker required)"
    }


def logs_recent(hours: int = 24, limit: int = 100):
    """Get recent logs from system (last N hours).
    
    Args:
        hours: Number of hours to look back (default: 24)
        limit: Maximum number of log entries to return (default: 100)
    """
    import platform
    
    logs = []
    observed_at = datetime.now(timezone.utc).isoformat()
    
    # Try journalctl first (Linux)
    if platform.system() == "Linux":
        try:
            cmd = [
                "journalctl",
                f"--since={hours} hours ago",
                "--no-pager",
                "--output=short",
                f"--lines={limit}"
            ]
            output = _run_command(cmd, timeout=30)
            
            for line in output.strip().split("\n"):
                if line.strip():
                    logs.append({
                        "line": line[:1000],  # Truncate very long lines
                        "source": "journalctl"
                    })
            
            return {
                "available": True,
                "source": "journalctl (systemd)",
                "classification": "internal",
                "external_delegation": False,
                "observed_at": observed_at,
                "time_range": f"last {hours} hours",
                "total_logs": len(logs),
                "logs": logs
            }
        except LogsUnavailable:
            pass
    
    # Fallback: Docker logs
    try:
        cmd = ["docker", "ps", "-q"]
        container_ids = _run_command(cmd).strip().split("\n")
        
        for container_id in container_ids[:5]:
            if not container_id:
                continue
            
            try:
                cmd = [
                    "docker", "logs",
                    f"--since={hours}h",
                    "--tail=50",
                    container_id
                ]
                output = _run_command(cmd, timeout=10)
                
                for line in output.split("\n"):
                    if line.strip():
                        logs.append({
                            "line": line[:1000],
                            "source": f"docker:{container_id[:12]}"
                        })
            except LogsUnavailable:
                continue
        
        return {
            "available": True,
            "source": "Docker logs",
            "classification": "internal",
            "external_delegation": False,
            "observed_at": observed_at,
            "time_range": f"last {hours} hours",
            "total_logs": len(logs),
            "logs": logs
        }
    except Exception:
        pass
    
    return {
        "available": False,
        "error": "No log source available"
    }


def logs_search(pattern: str, service: str = "all", limit: int = 50):
    """Search logs for a specific pattern (regex).
    
    Args:
        pattern: Regex pattern to search for
        service: Service name to filter (default: "all")
        limit: Maximum number of results (default: 50)
    """
    import platform
    
    results = []
    observed_at = datetime.now(timezone.utc).isoformat()
    
    # Validate pattern
    try:
        re.compile(pattern)
    except re.error:
        return {
            "available": False,
            "error": "Invalid regex pattern"
        }
    
    # Try journalctl first (Linux)
    if platform.system() == "Linux":
        try:
            cmd = [
                "journalctl",
                "--no-pager",
                "--output=short",
                f"--lines=500"
            ]
            
            if service != "all":
                cmd.extend(["--unit", service])
            
            output = _run_command(cmd, timeout=30)
            
            # Search for pattern
            for line in output.split("\n"):
                if re.search(pattern, line, re.IGNORECASE):
                    results.append({
                        "line": line[:1000],
                        "source": "journalctl",
                        "matched_pattern": pattern
                    })
                    
                    if len(results) >= limit:
                        break
            
            return {
                "available": True,
                "source": "journalctl (systemd)",
                "classification": "internal",
                "external_delegation": False,
                "observed_at": observed_at,
                "pattern": pattern,
                "service": service,
                "total_matches": len(results),
                "results": results
            }
        except LogsUnavailable:
            pass
    
    # Fallback: Docker logs
    try:
        cmd = ["docker", "ps", "-q"]
        container_ids = _run_command(cmd).strip().split("\n")
        
        for container_id in container_ids[:5]:
            if not container_id:
                continue
            
            try:
                cmd = ["docker", "logs", "--tail=100", container_id]
                output = _run_command(cmd, timeout=10)
                
                for line in output.split("\n"):
                    if re.search(pattern, line, re.IGNORECASE):
                        results.append({
                            "line": line[:1000],
                            "source": f"docker:{container_id[:12]}",
                            "matched_pattern": pattern
                        })
                        
                        if len(results) >= limit:
                            break
            except LogsUnavailable:
                continue
        
        return {
            "available": True,
            "source": "Docker logs",
            "classification": "internal",
            "external_delegation": False,
            "observed_at": observed_at,
            "pattern": pattern,
            "service": service,
            "total_matches": len(results),
            "results": results
        }
    except Exception:
        pass
    
    return {
        "available": False,
        "error": "No log source available"
    }
