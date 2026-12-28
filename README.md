# Agente Zero

**Agente de IA local para operação e segurança de infraestrutura.** O Agente Zero roda inteiramente na máquina do operador, usa um modelo de linguagem local (Ollama) e executa tarefas reais de diagnóstico, monitorização e manutenção sobre servidores próprios, com classificação de risco e aprovação humana para tudo o que altera o ambiente.

> Projeto de portfólio. Todos os endereços, nomes de hosts e domínios do repositório são fictícios (`10.20.0.0/24`, `*.homelab.example`); a configuração real de cada ambiente fica num `.env` local, que nunca é versionado.

---

## Destaques

- **Privacidade por padrão:** inferência local, API só em loopback e nenhum envio a serviços de nuvem sem configuração explícita.
- **Agente com ferramentas:** 114 ferramentas em 19 categorias (nós do lab, rede, OSINT, memória, arquivos, tela, voz, Paperclip, entre outras), com chamada nativa de ferramentas do Ollama e reserva em modo JSON.
- **Segurança operacional:** cada comando é classificado como leitura, mudança ou destrutivo; mudanças exigem confirmação, escopos de varredura são limitados por rede e respostas de erro nunca expõem detalhes internos.
- **Memória de longo prazo:** fatos com origem e idade, compactação de conversas e recuperação por relevância, persistidos em SQLite.
- **Base de conhecimento:** leitura de um vault Obsidian como fonte de contexto, sempre só leitura.
- **Fiabilidade:** fila persistente com snapshots, reserva atómica, relatórios idempotentes e reconciliação conservadora; backup automático no arranque.
- **Multiplataforma:** Linux (systemd `--user`, Secret Service) e Windows (DPAPI, PowerShell).
- **Qualidade:** 595 testes automatizados, executados sem rede e sem dados reais.

## Arquitetura

```mermaid
flowchart LR
    Op[Operador] -->|terminal / painel web| API[FastAPI<br/>127.0.0.1:8000]
    API --> Agent[Sessão do agente<br/>planeamento + ferramentas]
    Agent --> LLM[Ollama local<br/>Qwen 3.5]
    Agent --> Policy[Política de comandos<br/>risco + confirmação]
    Policy --> Nodes[Nós do lab<br/>SSH / daemon]
    Agent --> Mem[(Memória SQLite)]
    Agent --> KB[Vault Obsidian<br/>só leitura]
    API --> Queue[Fila persistente<br/>e agenda]
    API --> MCP[Servidor MCP<br/>para outros agentes]
    Agent --> Vault[Cofre do sistema<br/>Secret Service / DPAPI]
```

| Componente | Função |
|---|---|
| `core/main.py`, `core/routers/` | API FastAPI: chat com streaming (SSE), sessão ao vivo, ferramentas, memória, operações |
| `core/session/session_agent.py` | Laço do agente: escolha de ferramentas por assunto, autorização, execução e resposta |
| `core/guard/command_policy.py` | Classificação de risco de comandos (Linux e Windows) e redação de segredos na saída |
| `core/llm/local_model.py` | Adaptador do Ollama: limites de contexto e saída, cancelamento, raciocínio opcional |
| `core/brain/knowledge.py` | Memória de longo prazo com busca de texto completo e orçamento de tokens |
| `core/lab/node_router.py`, `core/lab/nodes.py` | Roteamento de comandos para os nós (SSH ou daemon inscrito) |
| `core/mcp_server.py` | Exposição das ferramentas por MCP, com autenticação por token |
| `core/guard/private_connections.py` | Credenciais no cofre do sistema operativo, nunca em disco |
| `core/sentinel.py` | Vigilância de arquivos e do lab com linha de base e alertas |

## Modelo de segurança

| Controle | Como |
|---|---|
| Superfície de rede | API, Ollama, MCP e gateway escutam em `127.0.0.1`; o Node Hub é o único serviço de rede, e é opcional |
| Autenticação | Chave de API obrigatória em todas as rotas; MCP e gateway com tokens próprios |
| Ações | Leituras rodam na hora; mudanças e ações destrutivas pedem confirmação, que pode ser concedida por sessão |
| Escopo | Varreduras só em `SCAN_ALLOWED_NETWORKS`; ferramentas de arquivo restritas a `AGENT_FILE_ROOTS` e só de leitura |
| Segredos | Cofre do sistema (Secret Service ou DPAPI); arquivos com cara de segredo nunca são lidos; saídas passam por redação |
| Erros | Mensagens genéricas, sem stack trace, caminhos ou nomes de módulo (coberto por testes) |
| Limites | Rate limiting por cliente, tempo máximo por pedido e número máximo de passos do agente |
| Perfil Laboratório | Modelo consultivo isolado: sem ferramentas, sem memória e sem acesso à base de conhecimento |

Detalhes em [SECURITY.md](SECURITY.md) e [docs/SEGURANCA-ESCOPO-E-ACOES.md](docs/SEGURANCA-ESCOPO-E-ACOES.md).

## Início rápido

### Linux

```bash
git clone https://github.com/root-teste/Agent-Zero.git
cd Agent-Zero
python3 -m venv .venv
.venv/bin/pip install -r requirements/lock.txt
.venv/bin/python -m core.setup      # gera .env com chave nova; tudo opcional fica desligado
./iniciar.sh                        # API em 127.0.0.1:8000
./scripts/linux/iniciar-chat.sh     # chat do agente no terminal
```

Guia completo, com Ollama, systemd e cofre: [docs/LINUX.md](docs/LINUX.md).

### Windows

```powershell
git clone https://github.com/root-teste/Agent-Zero.git
cd Agent-Zero
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements/lock.txt
python -m core.setup
.\Iniciar.ps1
```

### Modelo local

```bash
ollama pull qwen3.5:9b
# no .env:
AGENT_ZERO_ENABLE_LOCAL_MODEL=true
OLLAMA_MODEL=qwen3.5:9b
```

Detalhes e perfis em [docs/MODELOS-LOCAIS.md](docs/MODELOS-LOCAIS.md).

## Configuração

Toda a configuração vem de variáveis de ambiente; o modelo comentado está em [`.env.example`](.env.example).

| Grupo | Variáveis principais |
|---|---|
| Núcleo | `SYSTEM_API_KEY`, `AGENT_ZERO_DATA_DIR`, `LOG_LEVEL` |
| Modelo | `AGENT_ZERO_ENABLE_LOCAL_MODEL`, `OLLAMA_URL`, `OLLAMA_MODEL`, `OLLAMA_LAB_MODEL`, `OLLAMA_NUM_CTX`, `OLLAMA_NUM_PREDICT` |
| Lab | `LAB_NETWORK`, `LAB_HOST_*`, `NODE_SSH_USERS`, `SCAN_ALLOWED_NETWORKS` |
| Conhecimento | `SECOND_BRAIN_ROOT`, `AGENT_FILE_ROOTS`, `AGENT_ZERO_ENABLE_SEMANTIC_MEMORY`, `OLLAMA_EMBED_MODEL` |
| Integrações | `PAPERCLIP_URL`, `PAPERCLIP_COMPANY_ID`, `NINEROUTER_URL`, `WAZUH_API_URL`, `TLS_CHECK_HOSTS` |
| Funções opcionais | `AGENT_ZERO_ENABLE_SCRIPT_EXECUTION`, `AGENT_ZERO_ENABLE_SCHEDULER`, `AGENT_ZERO_ENABLE_WAZUH`, `AGENT_ZERO_ENABLE_PUBLIC_DELEGATION` (todas desligadas por padrão) |

## Ferramentas do agente

| Categoria | Exemplos |
|---|---|
| Nós do lab | `node.health`, `node.exec`, `node.audit`, `node.logs`, `node.fix` |
| Rede | `net.check`, `network.inventory`, `http.request`, `lab.sweep`, `lab.changes` |
| Segurança | `pentest.scan` (escopo limitado), `osint.dossier` e mais 12 ferramentas OSINT |
| Conhecimento | `brain.search`, `files.search`, `files.read`, `memory.recall`, `memory.learn` |
| Serviços | Monitores de saúde de aplicações self-hosted, Wazuh (leitura), Paperclip |
| Interface | `screen.describe`, `screen.shot`, `input.*` (X11/Windows), voz local |
| Vigilância | `watch.file`, `alerts.list` |

## API

| Rota | Descrição |
|---|---|
| `GET /health` | Estado e funções ativas |
| `GET /diagnostics` | Diagnóstico completo (sem segredos) |
| `GET/POST /chat/conversations` | Conversas persistentes, com paginação |
| `POST /chat/conversations/{id}/messages` | Mensagem com streaming SSE opcional e cancelamento |
| `POST /chat/live/{id}/ask` | Pedido ao agente com ferramentas, transmitido ao vivo |
| `POST /chat/live/{id}/decide` | Aprovar ou recusar uma ação proposta |
| `GET /tools`, `POST /tools/{id}/run` | Catálogo e execução de ferramentas de leitura |
| `POST /memory/search` | Busca na base de conhecimento |
| `GET /operations/status` | Estado da fila e da agenda |

## Testes

```bash
.venv/bin/python -m pytest -q
```

A suíte cobre o laço do agente, a política de comandos, a autorização de ações, o isolamento do perfil Laboratório, a fila, a memória, o cofre, os adaptadores de modelo e a ausência de vazamento de informação em erros. Os testes não usam rede nem dados reais: `tests/conftest.py` fixa um banco temporário e endereços fictícios.

## Estrutura

```
Agent-Zero/
├── core/              núcleo: API, agente, políticas, integrações
│   ├── session/       conversa do agente, tarefas, agenda, delegação
│   ├── llm/           modelo local e na nuvem
│   ├── brain/         memória de longo prazo e notas
│   ├── lab/           nós, SSH, rede e monitores
│   ├── guard/         política de comandos, escopo, login, credenciais
│   ├── recon/         OSINT, Shodan, pentest, Wazuh
│   ├── integrations/  Immich, calendário, Paperclip, mensagens
│   ├── media/         tela, voz, transcrição
│   ├── ops/           backup, restauração, diagnóstico, fila
│   ├── toolbox/       catálogo de ferramentas e leitura de arquivos
│   └── routers/       rotas FastAPI
├── cli/               chat do agente no terminal (az chat)
├── agent/             daemon dos nós e worker de scripts
├── tests/             suíte automatizada
├── docs/              documentação técnica
├── scripts/           chat, MCP, gateway, Node Hub, sentinela e autostart
│   ├── linux/         versões .sh
│   ├── windows/       versões .ps1
│   └── dev/           utilitários de desenvolvimento
├── requirements/      dependências (base, dev, lock, voice-lock)
└── iniciar / parar    início e parada da API (.sh no Linux, .ps1 no Windows)
```

## Documentação

- [Linux: instalação, systemd, cofre e endereços](docs/LINUX.md)
- [Modelos locais](docs/MODELOS-LOCAIS.md)
- [Busca por significado na memória](docs/BUSCA-POR-SIGNIFICADO.md)
- [Escopo, memória e ações](docs/SEGURANCA-ESCOPO-E-ACOES.md)
- [OSINT, sentinela e diagnóstico](docs/OSINT-E-SENTINELA.md)
- [Pesquisa na web](docs/PESQUISA-NA-WEB.md)
- [OSINT de pessoas, empresas e fotos](docs/OSINT-DE-PESSOAS.md)
- [Fiabilidade da fila e do banco](docs/FIABILIDADE-INTERNA.md)
- [Triagem de incidentes](docs/TRIAGEM-DE-INCIDENTES.md)
- [Wazuh em modo leitura](docs/WAZUH-LEITURA.md)
- [Voz local](docs/VOZ-LOCAL.md)
- [Conectores de dispositivos e gateway de IA](docs/DEVICES-AND-AI-GATEWAY.md)
- [Migração para a v0.5.0](docs/MIGRACAO-v0.5.0.md)
- [Política de publicação](docs/PUBLICACAO.md)

## Limitações conhecidas

- O executor de scripts não é isolado em sandbox; por isso vem desligado.
- Não há contenção de rede de saída no processo; o isolamento depende do firewall do host.
- A chave de API é única por instalação (sem RBAC por dispositivo).
- Captura e controle de tela dependem de X11; em Wayland a ferramenta se declara indisponível.
- Modelos de 9B parâmetros podem errar detalhes; respostas do perfil Laboratório devem ser conferidas.

## Roadmap

- Sandbox para o executor de scripts
- Identidade e permissões por dispositivo
- Contenção de rede de saída
- Painel web com autenticação própria

## Licença

Código publicado para consulta e demonstração. Todos os direitos reservados.
