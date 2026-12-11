# Agente Zero — núcleo local

Avaliação inicial em 01/11/2026: 39 de 50 casos sintéticos concluídos. A implementação posterior está em [Integrações privadas e recuperação](docs/INTEGRACOES-PRIVADAS.md), com escolha de álbum Immich na interface e aprovação de memória/agenda. Isso não recalcula a avaliação nem mede equivalência a IAs de nuvem.

**Versão 0.5.0** — Orquestrador pessoal local com chat, memória privada, ferramentas de diagnóstico e delegação pública controlada.

## 🎯 Visão Geral

O Agente Zero é um agente pessoal local que:
- **Conversa** pela interface web com histórico persistente
- **Consulta** o segundo cérebro (Obsidian) com referências
- **Monitoriza** o sistema com ferramentas de leitura seguras
- **Executa** tarefas em fila com snapshots e reconciliação
- **Delega** subtarefas públicas de forma controlada

**Privacidade por design**: dados privados permanecem locais; integrações privadas configuradas recebem somente o conteúdo autorizado para sua função. A contenção global de saída do processo ainda não está provada; ver Limitações.

## 🏗️ Arquitetura

```mermaid
flowchart TD
    U[Utilizador Web] --> API[FastAPI local]
    API --> Chat[Chat com streaming]
    API --> Tools[Ferramentas locais]
    API --> Queue[Fila persistente]
    Chat --> Model[Ollama local]
    Chat --> Brain[Segundo cérebro]
    Tools --> System[Diagnóstico]
    Queue --> Worker[Executor]
    Worker --> Exec[Executor legado, não isolado; worker isolado ainda não ativo]
```

## 🚀 Instalação Rápida

### Pré-requisitos
- Python 3.12+
- Ollama (para inferência local)
- Segundo cérebro Obsidian (opcional)

### Passos

```powershell
# 1. Clonar e entrar no diretório
git clone https://github.com/root-teste/Agent-Zero.git
cd Agent-Zero

# 2. Criar ambiente virtual
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 3. Instalar dependências
pip install -r requirements-lock.txt

# 4. Configurar ambiente
python -m core.setup --brain "C:\Caminho\Para\Segundo\Cerebro"

# 5. Iniciar serviços
.\Iniciar.ps1
```

Interface: aba **Agente Zero** do Lab Hub (http://10.20.0.109:3001) ou `az chat`. A API local fica em http://127.0.0.1:8000.

## 📊 Funcionalidades

### Chat com Streaming (v0.5.0)
- ✅ Geração em tempo real via Server-Sent Events
- ✅ Cancelamento de geração em curso
- ✅ Histórico persistente com paginação
- ✅ Perfis: Geral (com memória) e Laboratório (isolado)
- ✅ Rate limiting por cliente

```bash
# Exemplo: Streaming SSE
curl -N -H "x-api-key: SUA_CHAVE" \
  -d '{"content":"Olá","stream":true}' \
  http://127.0.0.1:8000/chat/conversations/1/messages
```

### Ferramentas de Diagnóstico (v0.5.0)

| Ferramenta | Descrição |
|------------|-----------|
| `system.snapshot` | Estado do computador (OS, CPU, Python) |
| `storage.snapshot` | Espaço em disco do banco de dados |
| `memory.status` | Disponibilidade do índice Obsidian |
| `process.status` | Memória e uptime do processo |
| `network.status` | Configuração de rede da API |
| `time.status` | Hora UTC e timezone local |
| `config.status` | Flags de configuração (sem segredos) |
| `backup.status` | Lista de backups disponíveis |
| `backup.create` | Criar backup manual |
| `wazuh.status` | Estado da Wazuh (se habilitado) |
| `wazuh.triage` | Triagem de monitorização com evidência e próximos passos de leitura |

```bash
# Listar ferramentas disponíveis
curl -H "x-api-key: SUA_CHAVE" http://127.0.0.1:8000/tools

# Executar ferramenta
curl -X POST -H "x-api-key: SUA_CHAVE" \
  -d '{}' http://127.0.0.1:8000/tools/process.status/run
```

### Monitorização (v0.5.0)

```bash
# Diagnóstico completo
curl -H "x-api-key: SUA_CHAVE" http://127.0.0.1:8000/diagnostics

# Resposta:
{
  "version": "0.5.0",
  "schema_revision": 7,
  "config": { ... },
  "system": { ... },
  "process": { ... },
  "storage": { ... },
  "time": { ... },
  "jobs": { ... },
  "conversations": 5,
  "backups": [ ... ]
}
```

### Fila de Tarefas com Fiabilidade

- **Snapshots**: código e argumentos congelados ao enfileirar
- **Reserva atómica**: claim com worker_id, token SHA-256 e heartbeat
- **Reports idempotentes**: digest de resultado previne duplicação
- **Reconciliação conservadora**: nunca repete execuções com efeito desconhecido
- **Estados**: pending → running → success/failed/timeout/uncertain/needs_review

```bash
# Ver estado da fila
curl -H "x-api-key: SUA_CHAVE" http://127.0.0.1:8000/operations/status
```

### Delegação Pública Controlada

Canal estritamente público para subtarefas externas:
- 3 templates fixos (fila, conector, relatório de segurança)
- Sem acesso a memória, conversa ou ferramentas
- Hash do pacote + verificação de integridade
- Envio desativado por padrão

```bash
# Preparar pacote público
curl -X POST -H "x-api-key: SUA_CHAVE" \
  -d '{"topic":"queue_design","language":"pt"}' \
  http://127.0.0.1:8000/delegations
```

## 🔒 Segurança

### Políticas Aplicadas
- ✅ **Loopback apenas**: API e Ollama em 127.0.0.1
- ✅ **Autenticação**: chave API obrigatória em todas as rotas
- ✅ **Rate limiting**: 10 msg/min (chat), 120 req/min (geral)
- ✅ **Logs estruturados**: sem segredos nem conteúdo privado
- ✅ **Backup automático**: no arranque e manual (7 backups)
- ✅ **Streaming com cancelamento**: Event por conversa
- ✅ **Ferramentas read-only**: sem shell nem argumentos livres
- ✅ **Segundo cérebro**: SQLite read-only, sem escrita

### Configuração

```env
# .env (gerado automaticamente)
SYSTEM_API_KEY=chave_aleatoria_de_32+_caracteres
OLLAMA_URL=http://127.0.0.1:11434
OLLAMA_MODEL=qwen3.5:9b
SECOND_BRAIN_ROOT=C:\Caminho\Segundo\Cerebro

# Opcionais
AGENT_ZERO_ENABLE_LOCAL_MODEL=true
AGENT_ZERO_ENABLE_SCRIPT_EXECUTION=false
AGENT_ZERO_ENABLE_SCHEDULER=false
AGENT_ZERO_ENABLE_WAZUH=false
AGENT_ZERO_ENABLE_PUBLIC_DELEGATION=false
LOG_LEVEL=INFO
```

## 🧪 Testes

```bash
# Executar suíte completa (94+ testes)
python -m pytest -q

# Com cobertura
python -m pytest --cov=core --cov=web

# Testes específicos
python -m pytest tests/test_chat_advanced.py -v
python -m pytest tests/test_tools_expanded.py -v
```

## 📝 Endpoints Principais

### Chat
- `GET /chat/conversations` — Lista conversas (paginado)
- `POST /chat/conversations` — Criar conversa
- `DELETE /chat/conversations/{id}` — Apagar conversa
- `GET /chat/conversations/{id}?limit=50&before=100` — Histórico paginado
- `POST /chat/conversations/{id}/messages` — Enviar mensagem (streaming opcional)
- `POST /chat/conversations/{id}/cancel` — Cancelar geração

### Ferramentas
- `GET /tools` — Catálogo de ferramentas
- `POST /tools/{tool_id}/run` — Executar ferramenta
- `POST /tools/plan` — Preparar plano de execução

### Monitorização
- `GET /health` — Health check
- `GET /diagnostics` — Diagnóstico completo
- `GET /operations/status` — Estado da fila

### Memória
- `POST /memory/search` — Buscar no segundo cérebro

### Delegação
- `POST /delegations` — Preparar pacote público

## 🔄 Fluxo de Trabalho

1. **Utilizador pergunta** → Chat com streaming
2. **Agent Zero consulta** → Segundo cérebro (se habilitado)
3. **Modelo local gera** → Ollama com Qwen3.5 9B
4. **Resposta em tempo real** → SSE para interface
5. **Histórico guardado** → SQLite persistente

## 📦 Estrutura do Projeto

```
Agent-Zero/
├── core/                    # Núcleo FastAPI
│   ├── main.py             # App principal
│   ├── routers/            # Endpoints
│   │   ├── chat.py         # Chat com streaming
│   │   ├── tools.py        # Ferramentas
│   │   └── operations.py   # Fila e estado
│   ├── tools.py            # Catálogo de ferramentas
│   ├── local_model.py      # Ollama (sync + streaming)
│   ├── memory.py           # Busca Obsidian
│   ├── queue_service.py    # Fila persistente
│   ├── rate_limiter.py     # Rate limiting
│   ├── backup.py           # Backup automático
│   └── logging_config.py   # Logs estruturados
├── web/                    # Interface Streamlit
├── tests/                  # 94+ testes
├── docs/                   # Documentação
└── requirements-lock.txt   # Dependências fixas
```

## 🚨 Limitações Conhecidas

- ❌ **Executor não isolado**: scripts executam no ambiente do processo (opt-in)
- ❌ **Sem contenção de rede**: API pode fazer chamadas externas
- ❌ **Sem RBAC por worker**: chave única partilhada
- ❌ **Sem autenticação da UI**: não expor em rede
- ⚠️ **Modelos não validados em produção**: apenas ensaios sintéticos

## 🛣️ Próximos Passos

- [ ] Sandbox para executor (Docker/WSL)
- [ ] Autenticação da UI (login/sessões)
- [ ] RBAC por worker (identidade por dispositivo)
- [ ] Firewall de saída (contenção de rede)
- [ ] Voz (Whisper + Piper)
- [ ] Integração com n8n/Prometheus/Wazuh
- [ ] Testes em produção com dados reais

## 📄 Licença

Projeto privado — consulta apenas o proprietário.

## 🔗 Links

- [Documentação de implementação](docs/IMPLEMENTACAO.md)
- [Fiabilidade interna](docs/FIABILIDADE-INTERNA.md)
- [Consolidação de tarefas, agendas e capacidade](docs/CONSOLIDACAO-INTERNA.md)
- [Triagem de incidentes de monitorização](docs/TRIAGEM-DE-INCIDENTES.md)
- [Auditoria de repetições, contexto e GPU](docs/AUDITORIA-LOOPS-E-GPU.md)
- [Objetivos, checkpoints e medições privadas](docs/OBJETIVOS-E-MEDICOES.md)
- [Orquestração local, espera pelo modelo e prévia Paperclip](docs/ORQUESTRACAO-LOCAL.md)
- [Delegação e ferramentas](docs/DELEGACAO-E-FERRAMENTAS.md)
- [Modelos locais](docs/MODELOS-LOCAIS.md)
- [Análise completa](../analise-2026-11-01/LEIA-PRIMEIRO.md)

---

**Nota**: Este projeto está em desenvolvimento ativo. A versão 0.5.0 adicionou streaming, cancelamento, rate limiting, backup automático, ferramentas expandidas e logs estruturados.
