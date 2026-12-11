# Integrações Externas - Agente Zero

Este documento descreve as integrações do Agente Zero com sistemas externos críticos.

## 📚 Segundo Cérebro

**Localização**: `C:\Users\<usuario>\OneDrive\Área de Trabalho\Projetos\segundo-cerebro`

### O que é?

O Segundo Cérebro é o sistema de gestão de conhecimento pessoal do utilizador, organizado em:

- **00-Inbox**: Captura rápida de ideias e notas temporárias
- **10-Projetos**: Projetos ativos e históricos
- **20-Areas**: Áreas de responsabilidade contínua (trabalho, saúde, finanças, etc.)
- **30-Recursos**: Conhecimento reutilizável, templates, referências
- **40-Arquivo**: Conteúdo arquivado, histórico
- **90-Config**: Configurações, integrações, auditorias

### Como o Agente Zero usa?

O Agente Zero **NÃO** escreve diretamente no Segundo Cérebro. Em vez disso:

1. **Leitura**: Pode consultar o índice FTS (Full-Text Search) do Segundo Cérebro para responder perguntas
2. **Escrita**: Usa o conector `notas` para criar novas notas no Obsidian (via API)
3. **Privacidade**: O conteúdo do Segundo Cérebro é **ESTRITAMENTE PRIVADO** - nunca é enviado para IAs externas

### Configuração

```bash
# .env
SECOND_BRAIN_ROOT=C:\Users\<usuario>\OneDrive\Área de Trabalho\Projetos\segundo-cerebro
```

### Endpoints Relacionados

- `POST /memory/search` - Pesquisa no Segundo Cérebro (apenas local)
- `POST /notas/` - Cria nova nota (requer Obsidian API configurada)

### Regras de Segurança

✅ **PODE**:
- Ler notas locais para contexto
- Criar novas notas via API do Obsidian
- Pesquisar conteúdo privado localmente

❌ **NUNCA**:
- Enviar conteúdo privado para IAs externas
- Expor caminhos ou nomes de ficheiros em erros
- Modificar notas sem autorização explícita
- Misturar contexto privado com público

---

## 🖥️ Servidor Local

**Localização**: `C:\Users\<usuario>\OneDrive\Área de Trabalho\Projetos Code\Servidor`

### O que é?

O servidor local é a infraestrutura de backend do utilizador, incluindo:

- **Servidor Principal** (10.20.0.90): Servidor-2 Servidor2
  - Docker containers (Wazuh, Prometheus, Grafana, n8n, etc.)
  - Armazenamento NFS/SMB
  - Serviços de rede (AdGuard, Nginx Proxy Manager)

- **Proxmox Host** (10.20.0.103): Lenovo Gerente
  - VMs de produção (Debian-serv, Agent-Zero)
  - VMs de laboratório (ParrotOS, testes)
  - Storage management

- **Serviços Principais**:
  - **Wazuh SIEM** (10.20.0.109:443) - Segurança e monitorização
  - **Prometheus** (10.20.0.109:9090) - Métricas
  - **Grafana** (10.20.0.109:3000) - Visualização
  - **n8n** (10.20.0.109:5678) - Automação
  - **9Router** (10.20.0.90:20128) - Gateway de modelos IA

### Como o Agente Zero usa?

O Agente Zero interage com o servidor através de:

1. **Dispositivos**: Conexão com sensores, câmaras, dispositivos IoT
2. **Modelos IA**: Uso do 9Router para aceder a modelos sem censura
3. **Monitorização**: Consulta de métricas e logs via Prometheus/Wazuh
4. **Automação**: Trigger de workflows no n8n

### Configuração

```bash
# .env
SERVER_ROOT=C:\Users\<usuario>\OneDrive\Área de Trabalho\Projetos Code\Servidor
WAZUH_API_URL=https://10.20.0.109:443
PROMETHEUS_URL=http://10.20.0.109:9090
N8N_URL=http://10.20.0.109:5678
NINEROUTER_URL=http://10.20.0.90:20128
```

### Endpoints Relacionados

- `POST /devices/` - Registar dispositivo
- `POST /devices/{id}/query` - Consultar dispositivo
- `POST /ai/query` - Consultar modelo IA via 9Router
- `GET /metrics/` - Métricas do sistema

### Regras de Segurança

✅ **PODE**:
- Consultar dispositivos autorizados
- Usar modelos IA locais via 9Router
- Ler métricas de monitorização
- Trigger de workflows aprovados

❌ **NUNCA**:
- Expor credenciais do servidor
- Executar comandos sem autorização
- Enviar dados privados para fora da rede local
- Modificar configurações críticas sem aprovação

---

## 🔐 Modelo de Confiança

### Níveis de Confiança

1. **Local (Privado)**:
   - Segundo Cérebro completo
   - Base de dados local
   - Logs e configurações
   - **NUNCA sai do dispositivo**

2. **Rede Local (Interno)**:
   - Servidor local (10.20.0.x)
   - Dispositivos IoT
   - Serviços Docker
   - **Pode ser acedido, mas não compartilhado externamente**

3. **Externo (Público)**:
   - IAs externas (APIs)
   - Serviços cloud
   - **APENAS dados explicitamente marcados como públicos**

### Fluxo de Dados

```
┌─────────────────────────────────────┐
│         SEGUNDO CÉREBRO             │
│    (Estritamente Privado)           │
│  - Notas pessoais                   │
│  - Projetos                         │
│  - Conhecimento                     │
└──────────────┬──────────────────────┘
               │
               │ (Leitura Local)
               ▼
┌─────────────────────────────────────┐
│         AGENTE ZERO                 │
│    (Orquestrador Central)           │
│  - Valida pedidos                   │
│  - Filtra dados privados            │
│  - Decide o que pode sair           │
└──────────────┬──────────────────────┘
               │
        ┌──────┴──────┐
        │             │
        ▼             ▼
┌──────────────┐  ┌──────────────┐
│  REDE LOCAL  │  │   EXTERNO    │
│  (Interno)   │  │  (Público)   │
│              │  │              │
│ - Servidor   │  │ - IAs APIs   │
│ - Dispositivos│ │ - Cloud      │
│ - IoT        │  │              │
└──────────────┘  └──────────────┘
   Dados internos   APENAS dados
   permitidos       públicos/
                    sintéticos
```

---

## 🛠️ Para Agentes de IA

### Ao trabalhar com o Segundo Cérebro:

1. **NUNCA** exponhas caminhos completos em mensagens de erro
2. **SEMPRE** valida se o conteúdo pode ser compartilhado antes de enviar
3. **USA** a função `validate_privacy()` antes de qualquer operação externa
4. **LOGA** todas as operações de leitura/escrita

### Ao trabalhar com o Servidor:

1. **NUNCA** executes comandos sem autorização explícita
2. **SEMPRE** usa as credenciais do `.env`, nunca hardcodes
3. **VALIDA** IPs e portas antes de conectar
4. **LOGA** todas as interações com dispositivos

### Exemplo de Código Seguro

```python
from core.security import validate_privacy, audit_log

# Pesquisa no Segundo Cérebro (local apenas)
def search_brain(query: str):
    results = second_brain.search(query)
    audit_log.info(f"Pesquisa local: {len(results)} resultados")
    return results

# Consulta dispositivo (rede local)
def query_device(device_id: str, capability: str):
    device = device_registry.get(device_id)
    if not device:
        raise HTTPException(404, "Dispositivo não encontrado")
    
    result = device.query(capability)
    audit_log.info(f"Consulta dispositivo: {device_id}")
    return result

# Consulta IA externa (APÓS validação de privacidade)
def query_external_ai(prompt: str, context: dict):
    # Valida se o contexto contém dados privados
    if validate_privacy(context) == "private":
        raise HTTPException(
            403, 
            "Dados privados não podem ser enviados para IA externa"
        )
    
    # Remove informações sensíveis
    safe_context = sanitize_for_external(context)
    
    # Envia para IA
    response = nine_router.query(prompt, safe_context)
    audit_log.info(f"Consulta IA externa: {len(response)} tokens")
    return response
```

---

## 📊 Monitorização

### Logs de Auditoria

Todas as integrações são logadas em:

- **Local**: `C:\Users\<usuario>\AppData\Local\AgentZero\logs\audit.json`
- **Wazuh**: Eventos de segurança em `https://10.20.0.109:443`
- **Prometheus**: Métricas em `http://10.20.0.109:9090`

### Alertas

Configura alertas para:

- ❌ Tentativas de acesso a dados privados
- ❌ Consultas a dispositivos não autorizados
- ❌ Erros de conexão com serviços críticos
- ✅ Uso normal de integrações (info)

---

## 🔄 Manutenção

### Atualizar Configurações

1. Edita `.env` com novos caminhos/URLs
2. Reinicia o Agente Zero: `.\Iniciar.ps1`
3. Valida integração: `pytest tests/test_integrations.py`

### Backup

- **Segundo Cérebro**: Sincronizado automaticamente via OneDrive
- **Servidor**: Backups diários em `/mnt/storage/backups/`
- **Agente Zero**: Base de dados em `C:\Users\<usuario>\AppData\Local\AgentZero\backups\`

### Troubleshooting

**Problema**: Agente não encontra o Segundo Cérebro
- **Solução**: Verifica `SECOND_BRAIN_ROOT` no `.env`

**Problema**: Não consegue conectar ao servidor
- **Solução**: Verifica se os serviços estão ativos em `STATUS-EXECUCAO.md`

**Problema**: Erro ao consultar modelo IA
- **Solução**: Verifica se o 9Router está ativo em `10.20.0.90:20128`

---

**Última atualização**: 2026-11-01  
**Versão**: 1.0  
**Status**: Ativo
