# Configuração de Integrações - Agente Zero

## 📍 Caminhos do Sistema

### Segundo Cérebro
```
C:\Users\<usuario>\OneDrive\Área de Trabalho\Projetos\segundo-cerebro
```

**Estrutura**:
- `00-Inbox/` - Notas temporárias
- `10-Projetos/` - Projetos ativos
- `20-Areas/` - Áreas de responsabilidade
- `30-Recursos/` - Conhecimento reutilizável
- `40-Arquivo/` - Histórico
- `90-Config/` - Configurações

**Acesso**: Leitura via FTS (Full-Text Search) local  
**Escrita**: Via Obsidian API (quando configurada)

---

### Servidor Local
```
C:\Users\<usuario>\OneDrive\Área de Trabalho\Projetos Code\Servidor
```

**Hosts Principais**:
- **Servidor-2 Servidor2**: `10.20.0.90`
- **Proxmox Gerente**: `10.20.0.103`
- **VM Debian-serv**: `10.20.0.109`

**Serviços**:
- **Wazuh SIEM**: `https://10.20.0.109:443`
- **Prometheus**: `http://10.20.0.109:9090`
- **Grafana**: `http://10.20.0.109:3000`
- **n8n**: `http://10.20.0.109:5678`
- **9Router**: `http://10.20.0.90:20128`

---

## 🔐 Variáveis de Ambiente

### `.env` - Configuração Essencial

```bash
# Segundo Cérebro
SECOND_BRAIN_ROOT=C:\Users\<usuario>\OneDrive\Área de Trabalho\Projetos\segundo-cerebro

# Servidor
SERVER_ROOT=C:\Users\<usuario>\OneDrive\Área de Trabalho\Projetos Code\Servidor

# Serviços
WAZUH_API_URL=https://10.20.0.109:443
WAZUH_API_USER=admin
WAZUH_API_PASSWORD=<password>

PROMETHEUS_URL=http://10.20.0.109:9090
GRAFANA_URL=http://10.20.0.109:3000
N8N_URL=http://10.20.0.109:5678
NINEROUTER_URL=http://10.20.0.90:20128

# Modelos IA
HUIHUI_ENDPOINT=http://10.20.0.90:20128
WIZARDLM_ENDPOINT=http://10.20.0.90:20128

# Dispositivos
DEVICE_REGISTRY_PATH=./devices.json
MAX_DEVICE_DATA_SIZE=1048576  # 1MB

# Segurança
UI_AUTH_ENABLED=true
UI_AUTH_USERNAME=admin
UI_AUTH_PASSWORD_HASH=<hash>
UI_SESSION_SECRET=<secret>

# Rate Limiting
RATE_LIMIT_CHAT=10
RATE_LIMIT_CHAT_WINDOW=60
RATE_LIMIT_GENERAL=120
RATE_LIMIT_GENERAL_WINDOW=60

# CORS (para acesso público)
ALLOWED_ORIGINS=   # vazio por padrão; só preencha se um navegador chamar a API direto
```

---

## 🧪 Testes de Integração

### Testar Segundo Cérebro

```bash
# Pesquisa local
pytest tests/test_memory.py -v

# Validação de privacidade
pytest tests/test_privacy.py -v
```

### Testar Servidor

```bash
# Conexão com dispositivos
pytest tests/test_devices_and_ai_security.py -v

# Consulta de modelos IA
pytest tests/test_ai_gateway.py -v
```

### Testar Integrações Completas

```bash
# Suíte completa
pytest -q

# Apenas integrações
pytest tests/test_integrations.py -v
```

---

## 📚 Documentação Relacionada

- [INTEGRACOES-EXTERNAS.md](INTEGRACOES-EXTERNAS.md) - Guia detalhado de integrações
- [AGENTS.md](AGENTS.md) - Regras para agentes de IA
- [SECURITY.md](SECURITY.md) - Política de segurança
- [DEVICES-AND-AI-GATEWAY.md](DEVICES-AND-AI-GATEWAY.md) - API de dispositivos e IA

---

## 🛠️ Comandos Úteis

### Iniciar Agente Zero
```bash
.\Iniciar.ps1
```

### Parar Agente Zero
```bash
.\Parar.ps1
```

### Verificar Status
```bash
curl http://127.0.0.1:8000/health
```

### Ver Logs
```bash
Get-Content C:\Users\<usuario>\AppData\Local\AgentZero\logs\audit.json -Tail 50
```

### Backup Manual
```bash
.\.venv\Scripts\python.exe -m core.backup
```

---

## 🔍 Troubleshooting

### Segundo Cérebro não encontrado
```bash
# Verifica se o caminho existe
Test-Path "C:\Users\<usuario>\OneDrive\Área de Trabalho\Projetos\segundo-cerebro"

# Verifica variável de ambiente
$env:SECOND_BRAIN_ROOT
```

### Servidor não responde
```bash
# Testa conectividade
Test-NetConnection -ComputerName 10.20.0.90 -Port 20128
Test-NetConnection -ComputerName 10.20.0.109 -Port 443

# Verifica serviços
curl -k https://10.20.0.109:443/api/agents
curl http://10.20.0.109:9090/api/v1/targets
```

### Modelos IA não respondem
```bash
# Testa 9Router
curl http://10.20.0.90:20128/v1/models

# Verifica configuração
$env:NINEROUTER_URL
```

---

## 📊 Monitorização

### Dashboard Grafana
```
http://10.20.0.109:3000
```

### Métricas Prometheus
```
http://10.20.0.109:9090/targets
```

### Logs Wazuh
```
https://10.20.0.109:443/app/discover
```

### n8n Workflows
```
http://10.20.0.109:5678
```

---

**Última atualização**: 2026-11-01  
**Versão**: 1.0
