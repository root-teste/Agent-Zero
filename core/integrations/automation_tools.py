"""Automation tools - n8n, scripts, and scheduled tasks."""
import json
import requests
from datetime import datetime, timezone

from ..config import settings


class AutomationUnavailable(Exception):
    pass


def _get_n8n_workflows() -> list[dict]:
    """Get active workflows from n8n."""
    try:
        # n8n API endpoint
        response = requests.get(
            f"http://{settings.LAB_HOST_APPS}:5678/api/v1/workflows",
            headers={"Accept": "application/json"},
            timeout=(3, 10)
        )
        
        if response.status_code != 200:
            return []
        
        data = response.json()
        workflows = []
        
        for workflow in data.get("data", []):
            workflows.append({
                "id": workflow.get("id"),
                "name": workflow.get("name", "unknown"),
                "active": workflow.get("active", False),
                "created_at": workflow.get("createdAt", ""),
                "updated_at": workflow.get("updatedAt", ""),
                "tags": [tag.get("name") for tag in workflow.get("tags", [])]
            })
        
        return workflows
    except Exception:
        return []


def _get_n8n_executions(limit: int = 20) -> list[dict]:
    """Get recent executions from n8n."""
    try:
        response = requests.get(
            f"http://{settings.LAB_HOST_APPS}:5678/api/v1/executions",
            params={"limit": limit},
            headers={"Accept": "application/json"},
            timeout=(3, 10)
        )
        
        if response.status_code != 200:
            return []
        
        data = response.json()
        executions = []
        
        for execution in data.get("data", []):
            executions.append({
                "id": execution.get("id"),
                "workflow_id": execution.get("workflowId"),
                "status": execution.get("status", "unknown"),
                "started_at": execution.get("startedAt", ""),
                "stopped_at": execution.get("stoppedAt", ""),
                "mode": execution.get("mode", "unknown")
            })
        
        return executions
    except Exception:
        return []


def automation_n8n():
    """Get n8n automation platform status.
    
    Returns:
    - Active workflows
    - Recent executions
    - Platform health
    """
    workflows = _get_n8n_workflows()
    executions = _get_n8n_executions()
    
    observed_at = datetime.now(timezone.utc).isoformat()
    
    # Calculate statistics
    active_workflows = sum(1 for w in workflows if w.get("active"))
    recent_success = sum(1 for e in executions if e.get("status") == "success")
    recent_failed = sum(1 for e in executions if e.get("status") == "error")
    
    return {
        "available": True,
        "source": "n8n API",
        "classification": "internal",
        "external_delegation": False,
        "observed_at": observed_at,
        "total_workflows": len(workflows),
        "active_workflows": active_workflows,
        "recent_executions": len(executions),
        "recent_success": recent_success,
        "recent_failed": recent_failed,
        "workflows": workflows,
        "executions": executions
    }


def automation_tasks():
    """List scheduled tasks and cron jobs.
    
    Checks:
    - System cron jobs
    - systemd timers
    - Agent Zero scheduled tasks
    """
    import subprocess
    
    tasks = []
    
    # 1. Check system cron (if available)
    try:
        result = subprocess.run(
            ["crontab", "-l"],
            capture_output=True,
            text=True,
            timeout=5
        )
        if result.returncode == 0:
            for line in result.stdout.split("\n"):
                if line.strip() and not line.startswith("#"):
                    tasks.append({
                        "type": "cron",
                        "schedule": line.split()[:5],
                        "command": " ".join(line.split()[5:]),
                        "source": "user crontab"
                    })
    except Exception:
        pass
    
    # 2. Check systemd timers (if available)
    try:
        result = subprocess.run(
            ["systemctl", "list-timers", "--all", "--no-pager", "--plain"],
            capture_output=True,
            text=True,
            timeout=5
        )
        if result.returncode == 0:
            lines = result.stdout.strip().split("\n")
            for line in lines[1:]:  # Skip header
                if line.strip() and "timer" in line.lower():
                    parts = line.split()
                    if len(parts) >= 4:
                        tasks.append({
                            "type": "systemd_timer",
                            "name": parts[0],
                            "next_run": parts[1],
                            "left": parts[2],
                            "last_run": parts[3] if len(parts) > 3 else "unknown"
                        })
    except Exception:
        pass
    
    # 3. Check Agent Zero scheduled tasks
    if settings.SCHEDULER_ENABLED or settings.AGENT_SCHEDULER_ENABLED:
        try:
            from ..session import agent_schedules
            # Get scheduled tasks from Agent Zero
            scheduled = agent_schedules.list_schedules()
            for schedule in scheduled:
                tasks.append({
                    "type": "agent_zero",
                    "name": schedule.get("name"),
                    "schedule": schedule.get("schedule"),
                    "enabled": schedule.get("enabled", False),
                    "source": "Agent Zero scheduler"
                })
        except Exception:
            pass
    
    observed_at = datetime.now(timezone.utc).isoformat()
    
    return {
        "available": True,
        "source": "Multi-source (cron + systemd + Agent Zero)",
        "classification": "internal",
        "external_delegation": False,
        "observed_at": observed_at,
        "total_tasks": len(tasks),
        "tasks": tasks
    }


def automation_scripts():
    """List available automation scripts.
    
    Scans common script directories:
    - /srv/scripts (if accessible)
    - Agent Zero tools
    - User scripts
    """
    import os
    from pathlib import Path
    
    scripts = []
    
    # Common script locations
    # Pastas de scripts vêm do .env (SERVER_ROOT); nada de caminho pessoal no código.
    server_root = os.getenv("SERVER_ROOT", "").strip()
    script_dirs = [Path(server_root) / "deploy" / "scripts", Path(server_root) / "automacao"] if server_root else []
    
    for script_dir in script_dirs:
        if script_dir.exists() and script_dir.is_dir():
            for script_file in script_dir.glob("*"):
                if script_file.is_file() and script_file.suffix in [".sh", ".ps1", ".py", ".bat"]:
                    try:
                        stat = script_file.stat()
                        scripts.append({
                            "name": script_file.name,
                            "path": str(script_file),
                            "type": script_file.suffix,
                            "size_bytes": stat.st_size,
                            "modified_at": datetime.fromtimestamp(stat.st_mtime, timezone.utc).isoformat()
                        })
                    except Exception:
                        pass
    
    observed_at = datetime.now(timezone.utc).isoformat()
    
    return {
        "available": True,
        "source": "Filesystem scan",
        "classification": "internal",
        "external_delegation": False,
        "observed_at": observed_at,
        "total_scripts": len(scripts),
        "scripts": scripts
    }
