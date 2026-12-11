---
title: "Roadmap alinhado — Agente Zero como 'mãos' do Paperclip"
data: "2026-11-09"
estado: "aprovação de sequência + 3 decisões de infra pendentes"
---
# Roadmap alinhado — Agente Zero × Paperclip (09/11/2026)

## Virada de chave
Descobrimos que o **Paperclip** (open-source MIT, self-hosted, rodando no **.109**) já é um **control plane de agentes**: roteamento de modelos (local→grátis→pago) com **budget/custo por provedor**, **secrets com aprovação**, **skills**, **ferramentas via MCP com portões read/write/destructive**, e **autonomia real** (heartbeats + issues + runner-goal + watchdog + approvals). Reconstruir isso no Agente Zero seria desperdício.

**Decisão:** o **Agente Zero vira as "mãos" locais do Paperclip** — expõe o modelo da RTX, o conhecimento do home-lab, as ferramentas de pentest, a ingestão de gadgets, o segundo cérebro e a escrita no Vaultwarden. O Paperclip orquestra, roteia, controla budget, guarda segredos e roda a autonomia.

## Topologia (do Inventário de ativos)
- **.109** VM102 — **Paperclip** (Docker, :3100), **Vaultwarden** (:8082)
- **.104** Desktop Windows — **RTX 3060 + Ollama + Agente Zero + Whisper + USB dos gadgets**
- **.90** Servidor-2 — **9Router** (:20128), **NPM** (proxy/HTTPS), pipeline **HiDock**
- CA interna: `C:\Users\<usuario>\.step\certs\ca.crt` (step-ca)

## Mapa: pedido → mecanismo do Paperclip (não reconstruir)
| Capacidade | Mecanismo Paperclip | Lado do Agente Zero |
| --- | --- | --- |
| Roteamento 0→3 + budget/log | Custom model providers + ai-connections + costs/budgets | Só **expor o Ollama** via HTTPS |
| Autonomia plan→exec→verify | Issues + heartbeats + runner-goal + watchdog + approvals | Definir **agente + rotina**; não reescrever `agent_loop` |
| Portão de aprovação de ação | MCP action = Allowed / **Ask first** / Off | Marcar writes como write/destructive |
| Acordar sabendo a rede | **Skill** instalada + rotina (cron) | Tool `network.route` + skill `home-lab-access` |
| Usar nmap/ferramentas | MCP action | Tool `pentest.*` (subprocess c/ guardrails) |
| Receber gadgets | MCP action + attachments/issues | Watcher de pasta no .104/.90 |
| Segredo → Vaultwarden | **MCP action "Ask first"** (bw CLI) | Vaultwarden NÃO é secret-provider documentado → fica no AZ |
| Segundo cérebro | MCP tool `brain.search` + skills | Manter `/brain/*`, tirar da UI |

## Workstreams (reescritos)

### WS-A — Agente Zero MCP server (a base de tudo)  ⟵ COMEÇAR AQUI
Expor as ferramentas locais do AZ como **MCP server HTTP** no .104 e registrar no Paperclip (Connectors → "Connect your own MCP server", URL HTTPS).
- Reaproveita módulos existentes: `network_tools`, `pentest_tools`, `homelab_tools`, `memory/brain`, `device_connectors`, + novo `vault` (bw).
- Cada ação declara read/write/destructive → Paperclip aplica Allowed/**Ask first**/Off.
- Arquivos: novo `core/mcp_server.py` (adapta o catálogo `core/tools.py` para MCP); HTTPS via NPM.

### WS-B — Memória de rede + skill (a dor-título, resolvida certo)
- Tools `network.inventory` / `network.route` sobre store persistente semeado de `segundo-cerebro/90-Config/ativos.json`.
- **Skill `home-lab-access`** (SKILL.md + frontmatter) instalada por empresa (`POST /api/companies/{companyId}/skills/import`) → **qualquer modelo/agente** do Paperclip acorda sabendo as rotas. Resolve a amnésia na camada do Paperclip (skills+MCP são model-agnostic).

### WS-C — Modelo local no Paperclip
- Expor Ollama (.104) via **9Router (.90)** atrás de **HTTPS (NPM)** e registrar como **Custom model provider** (formato Chat Completions).
- Paperclip faz 0→3 + budget. **"Privado só se eu marcar"** = agentes privados fixados na conexão local; tarefa marcada pode usar conexão paga.

### WS-D — Separar segundo cérebro da tela
- `web/app.py`: remover painéis "Segundo cérebro" e o grafo de "Rede"; manter `/brain/*` alimentando a tool `brain.search`. Limpar/reagrupar a sidebar.

### WS-E — Autonomia via Paperclip (não reescrever o loop)
- Criar o agente "Agente Zero" no Paperclip: instructions-bundle, tools MCP (WS-A), **rotina cron** "acordar e reconhecer a rede", políticas de aprovação.
- A crítica do GPT (3 passos/8 calls/90s/stub) deixa de importar: o laço autônomo passa a ser issues+heartbeats+watchdog com aprovações reais. O `agent_loop` local vira só fallback leve.

### WS-F — HiDock/gadgets → detecção de segredo → Vaultwarden (bw, aprovação)
- Watcher de pasta (.104/.90) → parse → vira issue/attachment ou nota do cérebro; detecção de segredo **rascunha** item e a escrita `bw` é **MCP action "Ask first"**.
- Liga ao pipeline `Servidor/deploy/hidock-whisper/ai_learning/` já existente.

## Sequência
**A → B → D → C → E → F.**

## Bloqueios de infra a decidir (antes do código)
1. **Como expor HTTPS** o MCP do AZ (.104) e o Ollama ao Paperclip (.109): via **NPM interno** (step-ca), **Cloudflare tunnel** (homelab.example) ou um **proxy loopback no .109**.
2. **Onde roda o MCP server** do AZ: no .104 (tem GPU/USB/gadgets) como serviço Windows sempre-ligado — confirmar.
3. **Acesso meu ao Paperclip:** pra configurar conexões/agente/skills eu preciso de uma **board API key / agent key** (ou navegar logado junto). Não faço login com senha.

## Fechado nesta virada
- Vaultwarden via **bw CLI** dentro do MCP do AZ (não é secret-provider do Paperclip). · Segredos nunca ecoados. · subprocess com allowlist/timeout. · Nada de scan no boot.
