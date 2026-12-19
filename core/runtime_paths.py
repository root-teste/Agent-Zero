"""Uma localização explícita para dados e estado do processo; sem criar ficheiros ao importar."""
import os
from pathlib import Path


def default_data_directory():
    """Pasta padrão: %LOCALAPPDATA%/AgentZero no Windows; $XDG_DATA_HOME/agent-zero no Linux."""
    if os.name == "nt":
        local = os.getenv("LOCALAPPDATA")
        return Path(local) / "AgentZero" if local else Path.home() / ".agent-zero"
    xdg = os.getenv("XDG_DATA_HOME", "").strip()
    base = Path(xdg) if xdg and Path(xdg).is_absolute() else Path.home() / ".local" / "share"
    return base / "agent-zero"


def data_directory():
    configured = os.getenv("AGENT_ZERO_DATA_DIR")
    if configured:
        return Path(configured).expanduser().resolve()
    local = os.getenv("LOCALAPPDATA")
    if local:  # compatibilidade: testes e instalações Windows definem LOCALAPPDATA
        return Path(local) / "AgentZero"
    return default_data_directory()


def ensure_private(path):
    """Cria a pasta só para o dono (0700 no Linux) e corrige permissões largas."""
    path = Path(path)
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    if os.name != "nt" and path.stat().st_mode & 0o077:
        path.chmod(0o700)
    return path
