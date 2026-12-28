import os
from pathlib import Path
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")

class Settings:
    API_KEY = os.getenv("SYSTEM_API_KEY", "")
    API_URL = os.getenv("API_URL", "http://127.0.0.1:8000")
    DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{(ROOT / 'system.db').as_posix()}")
    EXECUTION_ENABLED = os.getenv("AGENT_ZERO_ENABLE_SCRIPT_EXECUTION", "false").lower() == "true"
    SCHEDULER_ENABLED = os.getenv("AGENT_ZERO_ENABLE_SCHEDULER", "false").lower() == "true"
    AGENT_SCHEDULER_ENABLED = os.getenv("AGENT_ZERO_ENABLE_AGENT_SCHEDULER", "false").lower() == "true"
    SECOND_BRAIN_ROOT = os.getenv("SECOND_BRAIN_ROOT")
    LOCAL_MODEL_ENABLED = os.getenv("AGENT_ZERO_ENABLE_LOCAL_MODEL", "false").lower() == "true"
    OLLAMA_URL = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434")
    OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen3.5:9b")
    OLLAMA_REASONING = os.getenv("OLLAMA_REASONING", "false").lower() == "true"
    OLLAMA_STRUCTURED_REASONING = os.getenv("OLLAMA_STRUCTURED_REASONING", "true").lower() == "true"
    OLLAMA_TOOL_REASONING = os.getenv("OLLAMA_TOOL_REASONING", "false").lower() == "true"
    OLLAMA_VISION_REASONING = os.getenv("OLLAMA_VISION_REASONING", "true").lower() == "true"
    # Janela de contexto: medido em 16/11/2026 na RTX 3060 12 GB — 8k=7,6 GB, 16k=8,0 GB, 32k=8,2 GB de VRAM,
    # mesma velocidade (52 tok/s). 8k cortava o início do prompt depois de 3-4 resultados de ferramenta.
    OLLAMA_NUM_CTX = max(4096, min(int(os.getenv("OLLAMA_NUM_CTX", "32768")), 131072))
    OLLAMA_KEEP_ALIVE = os.getenv("OLLAMA_KEEP_ALIVE", "30m")
    # Limite de saida sem raciocinio; 1024 cortava respostas longas do laboratorio (done_reason=length).
    OLLAMA_NUM_PREDICT = max(256, min(int(os.getenv("OLLAMA_NUM_PREDICT", "1024")), 8192))
    OLLAMA_LAB_MODEL = os.getenv("OLLAMA_LAB_MODEL", "huihui_ai/qwen3.5-abliterated:9b")
    # Busca por significado na memória (core/brain/semantic.py). Modelo multilíngue de vetores, no mesmo Ollama.
    SEMANTIC_MEMORY_ENABLED = os.getenv("AGENT_ZERO_ENABLE_SEMANTIC_MEMORY", "false").lower() == "true"
    OLLAMA_EMBED_MODEL = os.getenv("OLLAMA_EMBED_MODEL", "bge-m3")
    OLLAMA_EMBED_CPU = os.getenv("OLLAMA_EMBED_CPU", "true").lower() == "true"
    SEMANTIC_MIN_SCORE = max(0.0, min(float(os.getenv("SEMANTIC_MIN_SCORE", "0.5")), 1.0))
    OBSERVATION_ENABLED = os.getenv("AGENT_ZERO_ENABLE_OBSERVATION", "false").lower() == "true"
    OBSERVATION_WHISPER_PYTHON = os.getenv("OBSERVATION_WHISPER_PYTHON", "")
    SPEECH_ENABLED = os.getenv("AGENT_ZERO_ENABLE_SPEECH", "false").lower() == "true"
    SPEECH_PYTHON = os.getenv("SPEECH_PYTHON", "")
    SPEECH_MODEL = os.getenv("SPEECH_MODEL", "")
    SPEECH_MODEL_EN = os.getenv("SPEECH_MODEL_EN", "")
    EXTERNAL_SPECIALIST_ENABLED = os.getenv("AGENT_ZERO_ENABLE_EXTERNAL_SPECIALIST", "false").lower() == "true"
    PUBLIC_DELEGATION_ENABLED = os.getenv("AGENT_ZERO_ENABLE_PUBLIC_DELEGATION", "false").lower() == "true"
    PUBLIC_AGENT_URL = os.getenv("PUBLIC_AGENT_URL", "")
    PUBLIC_AGENT_MODEL = os.getenv("PUBLIC_AGENT_MODEL", "")
    PUBLIC_AGENT_KEY = os.getenv("PUBLIC_AGENT_KEY", "")
    WORKER_ID = os.getenv("AGENT_ZERO_WORKER_ID", "local-worker")
    WAZUH_ENABLED = os.getenv("AGENT_ZERO_ENABLE_WAZUH", "false").lower() == "true"
    WAZUH_SSH_TARGET = os.getenv("WAZUH_SSH_TARGET", "")
    WAZUH_VM_ID = os.getenv("WAZUH_VM_ID", "")
    WAZUH_CONTAINER = os.getenv("WAZUH_CONTAINER", "")
    # API de gestão do Wazuh (leitura). A conta deve ser só de leitura (RBAC).
    WAZUH_API_URL = os.getenv("WAZUH_API_URL", "")
    WAZUH_API_USER = os.getenv("WAZUH_API_USER", "")
    WAZUH_API_PASSWORD = os.getenv("WAZUH_API_PASSWORD", "")
    # Certificado da CA que assina a API. Sem isto a ligação é recusada, salvo opção explícita abaixo.
    WAZUH_API_CA = os.getenv("WAZUH_API_CA", "")
    WAZUH_API_INSECURE_TLS = os.getenv("WAZUH_API_INSECURE_TLS", "false").lower() == "true"
    WAZUH_DASHBOARD_URL = os.getenv("WAZUH_DASHBOARD_URL", "")
    # Caminho antigo por SSH (liga como root ao Proxmox). Desligado por omissão; usar só até a API estar configurada.
    WAZUH_LEGACY_SSH_ENABLED = os.getenv("WAZUH_LEGACY_SSH_ENABLED", "false").lower() == "true"
    # Varreduras: só para redes listadas aqui. Padrão: a LAN própria.
    LAB_NETWORK = os.getenv("LAB_NETWORK", "10.20.0.0/24")
    # Endereços dos hosts do lab. Os padrões são fictícios (documentação); os reais ficam só no .env.
    LAB_HOST_APPS = os.getenv("LAB_HOST_APPS", "10.20.0.109")        # VM de aplicações (Docker)
    LAB_HOST_SERVER2 = os.getenv("LAB_HOST_SERVER2", "10.20.0.90")   # servidor de borda (Docker)
    LAB_HOST_PROXMOX = os.getenv("LAB_HOST_PROXMOX", "10.20.0.103")  # hipervisor
    LAB_HOST_DESKTOP = os.getenv("LAB_HOST_DESKTOP", "10.20.0.104")  # estação onde o núcleo roda
    SCAN_ALLOWED_NETWORKS = os.getenv("SCAN_ALLOWED_NETWORKS", LAB_NETWORK)
    SCAN_NMAP_PATH = os.getenv("SCAN_NMAP_PATH", "")
    # Shodan: chave só no .env. Consultas apenas para endereços dentro do escopo.
    SHODAN_API_KEY = os.getenv("SHODAN_API_KEY", "")
    RATE_LIMIT_CHAT = int(os.getenv("RATE_LIMIT_CHAT", "10"))
    RATE_LIMIT_CHAT_WINDOW = int(os.getenv("RATE_LIMIT_CHAT_WINDOW", "60"))
    RATE_LIMIT_GENERAL = int(os.getenv("RATE_LIMIT_GENERAL", "120"))
    RATE_LIMIT_GENERAL_WINDOW = int(os.getenv("RATE_LIMIT_GENERAL_WINDOW", "60"))

    def validate(self):
        if len(self.API_KEY) < 32 or self.API_KEY.startswith(("sua_chave", "SUBSTITUA")):
            raise RuntimeError("Configure SYSTEM_API_KEY com pelo menos 32 caracteres aleatórios.")

settings = Settings()
