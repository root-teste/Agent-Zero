"""Uma localização explícita para dados e estado do processo; sem criar ficheiros ao importar."""
import os
from pathlib import Path


def data_directory():
    configured = os.getenv("AGENT_ZERO_DATA_DIR")
    if configured:
        return Path(configured).expanduser().resolve()
    local = os.getenv("LOCALAPPDATA")
    return Path(local) / "AgentZero" if local else Path.home() / ".agent-zero"
