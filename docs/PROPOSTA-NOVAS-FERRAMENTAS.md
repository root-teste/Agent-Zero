# Proposta de Novas Ferramentas para Agent Zero

## 📋 Sumário Executivo

O Agent Zero atuará como **orquestrador central** do homelab, reduzindo tokens em APIs pagas e prevenindo vazamento de dados privados. Propomos adicionar **30+ ferramentas** que funcionarão **sempre ativas** no servidor, servindo para:
- **Aprendizagem**: buscar conhecimento no segundo cérebro
- **Análise**: monitorar infraestrutura e segurança
- **Ataque**: testes de penetração controlados (com autorização)

---

## 🔧 Categoria 1: Monitoramento de Rede (6 ferramentas)

### 1.1 `network.hosts`
**Descrição**: Lista todos os hosts ativos na rede local (usando dados do Wazuh + ARP)
**Uso**: `GET /tools/network.hosts/run`
**Retorna**: Lista de IPs, hostnames, MACs, último visto
**Fontes**: Wazuh agents, ARP cache, DHCP leases

### 1.2 `network.services`
**Descrição**: Lista serviços ativos em cada nó (Docker containers + systemd)
**Uso**: `GET /tools/network.services/run?host=10.20.0.109`
**Retorna**: Containers Docker, portas, status
**Fontes**: Docker API (via SSH/QGA), Wazuh FIM

### 1.3 `network.ports`
**Descrição**: Portas abertas e listeners em cada host
**Uso**: `GET /tools/network.ports/run?host=10.20.0.90`
**Retorna**: Lista de portas TCP/UDP abertas
**Fontes**: `ss -tuln` via SSH, Wazuh logcollector

### 1.4 `network.bandwidth`
**Descrição**: Uso de banda por host (últimos 5min)
**Uso**: `GET /tools/network.bandwidth/run`
**Retorna**: RX/TX por interface
**Fontes**: Prometheus node_exporter, Grafana API

### 1.5 `network.dns`
**Descrição**: Estado do DNS (AdGuard Home)
**Uso**: `GET /tools/network.dns/run`
**Retorna**: Queries/s, bloqueios, upstreams
**Fontes**: AdGuard API (http://10.20.0.90:8082)

### 1.6 `network.tunnels`
**Descrição**: Estado dos túneis (Cloudflare, SSH)
**Uso**: `GET /tools/network.tunnels/run`
**Retorna**: Túneis ativos, conexões estabelecidas
**Fontes**: cloudflared API, `ss` via SSH

---

## 🛡️ Categoria 2: Segurança (6 ferramentas)

### 2.1 `security.audit`
**Descrição**: Auditoria de segurança (senhas fracas, serviços expostos)
**Uso**: `POST /tools/security.audit/run`
**Retorna**: Lista de problemas encontrados
**Fontes**: Wazuh SCA, SSH config, Docker inspect

### 2.2 `security.certificates`
**Descrição**: Validade de certificados TLS
**Uso**: `GET /tools/security.certificates/run`
**Retorna**: Certificados expirando em <30 dias
**Fontes**: step-ca API, NPM API, OpenSSL

### 2.3 `security.firewall`
**Descrição**: Estado do firewall (iptables/UFW)
**Uso**: `GET /tools/security.firewall/run?host=10.20.0.103`
**Retorna**: Regras ativas, zonas
**Fontes**: `iptables -L` via SSH, Proxmox firewall

### 2.4 `security.fail2ban`
**Descrição**: Estado do fail2ban (IPs bloqueados)
**Uso**: `GET /tools/security.fail2ban/run`
**Retorna**: Jails ativos, IPs banidos
**Fontes**: `fail2ban-client status` via SSH

### 2.5 `security.vulnerabilities`
**Descrição**: Vulnerabilidades conhecidas (CVEs)
**Uso**: `GET /tools/security.vulnerabilities/run`
**Retorna**: Pacotes com CVEs críticos
**Fontes**: Wazuh vulnerability detector, Trivy

### 2.6 `security.logins`
**Descrição**: Logins recentes (SSH, web)
**Uso**: `GET /tools/security.logins/run`
**Retorna**: Últimos 50 logins (sucesso/falha)
**Fontes**: `/var/log/auth.log`, Wazuh alerts

---

## 📝 Categoria 3: Análise de Logs (5 ferramentas)

### 3.1 `logs.recent`
**Descrição**: Logs recentes de todos os serviços (últimas 24h)
**Uso**: `GET /tools/logs.recent/run?service=all&hours=24`
**Retorna**: Últimas 1000 linhas de log
**Fontes**: `journalctl`, Docker logs, Wazuh

### 3.2 `logs.search`
**Descrição**: Buscar em logs (regex)
**Uso**: `POST /tools/logs.search/run`
**Body**: `{"pattern": "ERROR", "service": "n8n", "limit": 100}`
**Retorna**: Linhas que correspondem ao padrão
**Fontes**: grep em logs, Elasticsearch (Wazuh Indexer)

### 3.3 `logs.errors`
**Descrição**: Erros críticos das últimas 6h
**Uso**: `GET /tools/logs.errors/run`
**Retorna**: Lista de erros agrupados por serviço
**Fontes**: `journalctl -p err`, Docker logs (stderr)

### 3.4 `logs.audit`
**Descrição**: Logs de auditoria (mudanças em arquivos críticos)
**Uso**: `GET /tools/logs.audit/run`
**Retorna**: Mudanças em /etc, /srv, Docker volumes
**Fontes**: Wazuh FIM (File Integrity Monitoring)

### 3.5 `logs.performance`
**Descrição**: Logs de performance (slow queries, timeouts)
**Uso**: `GET /tools/logs.performance/run`
**Retorna**: Queries >1s, requests >5s
**Fontes**: PostgreSQL slow_log, n8n execution logs

---

## 🏗️ Categoria 4: Infraestrutura (7 ferramentas)

### 4.1 `infra.containers`
**Descrição**: Lista de containers Docker em todos os hosts
**Uso**: `GET /tools/infra.containers/run`
**Retorna**: Nome, imagem, status, portas, uso de CPU/RAM
**Fontes**: Docker API (VM 102, Servidor-2)

### 4.2 `infra.services`
**Descrição**: Estado dos serviços systemd
**Uso**: `GET /tools/infra.services/run?host=10.20.0.90`
**Retorna**: Serviço, status (active/inactive/failed)
**Fontes**: `systemctl list-units` via SSH

### 4.3 `infra.disks`
**Descrição**: Estado dos discos (SMART, uso)
**Uso**: `GET /tools/infra.disks/run`
**Retorna**: Disco, uso%, SMART status, temperatura
**Fontes**: `smartctl`, `df -h` via SSH

### 4.4 `infra.backup`
**Descrição**: Estado dos backups
**Uso**: `GET /tools/infra.backup/run`
**Retorna**: Último backup, tamanho, sucesso/falha
**Fontes**: Proxmox vzdump, restic, script de backup

### 4.5 `infra.vms`
**Descrição**: Estado das VMs (Proxmox)
**Uso**: `GET /tools/infra.vms/run`
**Retorna**: VM ID, nome, status, CPU, RAM, disco
**Fontes**: Proxmox API (https://10.20.0.103:8006)

### 4.6 `infra.snapshots`
**Descrição**: Snapshots disponíveis
**Uso**: `GET /tools/infra.snapshots/run`
**Retorna**: Lista de snapshots (VM, LVM, ZFS)
**Fontes**: Proxmox API, `lvs`, `zfs list`

### 4.7 `infra.resources`
**Descrição**: Uso de recursos (CPU, RAM, disco) por host
**Uso**: `GET /tools/infra.resources/run`
**Retorna**: CPU%, RAM%, disco% por host
**Fontes**: Prometheus, Grafana API

---

## 🤖 Categoria 5: Automação (5 ferramentas)

### 5.1 `automation.tasks`
**Descrição**: Lista de tarefas agendadas (cron, systemd timers)
**Uso**: `GET /tools/automation.tasks/run`
**Retorna**: Tarefa, schedule, próximo run, último status
**Fontes**: `crontab -l`, `systemctl list-timers`

### 5.2 `automation.triggers`
**Descrição**: Executar automações manualmente
**Uso**: `POST /tools/automation.triggers/run`
**Body**: `{"task": "backup-daily"}`
**Retorna**: Status de execução, output
**Fontes**: systemd timers, scripts em /srv/scripts

### 5.3 `automation.n8n`
**Descrição**: Integração com n8n (workflows ativos)
**Uso**: `GET /tools/automation.n8n/run`
**Retorna**: Workflows ativos, últimas execuções
**Fontes**: n8n API (http://10.20.0.109:5678)

### 5.4 `automation.webhooks`
**Descrição**: Webhooks registrados
**Uso**: `GET /tools/automation.webhooks/run`
**Retorna**: URL, método, último trigger
**Fontes**: n8n webhooks, NPM redirects

### 5.5 `automation.scripts`
**Descrição**: Scripts disponíveis
**Uso**: `GET /tools/automation.scripts/run`
**Retorna**: Nome, caminho, descrição, última execução
**Fontes**: /srv/scripts, Agent Zero tools

---

## 🧠 Categoria 6: Inteligência Artificial (4 ferramentas)

### 6.1 `ai.models`
**Descrição**: Modelos disponíveis (Ollama, 9Router)
**Uso**: `GET /tools/ai.models/run`
**Retorna**: Nome, tamanho, quantization, status
**Fontes**: Ollama API, 9Router /v1/models

### 6.2 `ai.queue`
**Descrição**: Fila de processamento de IA
**Uso**: `GET /tools/ai.queue/run`
**Retorna**: Tarefas pendentes, em execução, concluídas
**Fontes**: Agent Zero queue_service

### 6.3 `ai.metrics`
**Descrição**: Métricas de uso de IA
**Uso**: `GET /tools/ai.metrics/run`
**Retorna**: Tokens usados, custo estimado, latência média
**Fontes**: Agent Zero inference_metrics, Prometheus

### 6.4 `ai.embeddings`
**Descrição**: Estado dos embeddings (vector search)
**Uso**: `GET /tools/ai.embeddings/run`
**Retorna**: Vetores indexados, tamanho do índice
**Fontes**: pgvector (hidock), FAISS

---

## 📞 Categoria 7: Comunicação (3 ferramentas)

### 7.1 `comm.notifications`
**Descrição**: Enviar notificações (Telegram, Discord)
**Uso**: `POST /tools/comm.notifications/run`
**Body**: `{"channel": "telegram", "message": "Backup concluído"}`
**Retorna**: Status de envio
**Fontes**: Telegram Bot API, Discord webhooks

### 7.2 `comm.messages`
**Descrição**: Gerenciar mensagens (Chatwoot)
**Uso**: `GET /tools/comm.messages/run`
**Retorna**: Mensagens não lidas, conversas ativas
**Fontes**: Chatwoot API (http://10.20.0.90:3001)

### 7.3 `comm.whatsapp`
**Descrição**: Integração com WhatsApp (Evolution API)
**Uso**: `GET /tools/comm.whatsapp/run`
**Retorna**: Instâncias ativas, últimas mensagens
**Fontes**: Evolution API (http://10.20.0.90:8080)

---

## 🎯 Categoria 8: Aprendizagem (4 ferramentas)

### 8.1 `learn.notes`
**Descrição**: Buscar no segundo cérebro (Obsidian)
**Uso**: `POST /tools/learn.notes/run`
**Body**: `{"query": "Wazuh", "limit": 10}`
**Retorna**: Notas relevantes com snippets
**Fontes**: Obsidian vault (read-only SQLite)

### 8.2 `learn.summarize`
**Descrição**: Resumir documentos longos
**Uso**: `POST /tools/learn.summarize/run`
**Body**: `{"text": "...", "max_tokens": 500}`
**Retorna**: Resumo do documento
**Fontes**: Ollama (modelo local)

### 8.3 `learn.recommend`
**Descrição**: Recomendar conteúdo baseado no contexto
**Uso**: `POST /tools/learn.recommend/run`
**Body**: `{"context": "Segurança Wazuh"}`
**Retorna**: Notas, documentos, links relacionados
**Fontes**: Obsidian, embeddings (pgvector)

### 8.4 `learn.flashcards`
**Descrição**: Gerar flashcards para estudo
**Uso**: `POST /tools/learn.flashcards/run`
**Body**: `{"topic": "Docker", "count": 10}`
**Retorna**: Lista de perguntas/respostas
**Fontes**: Ollama, Obsidian

---

## ⚔️ Categoria 9: Análise e Ataque (4 ferramentas)

**⚠️ ATENÇÃO**: Estas ferramentas requerem autorização explícita e logs detalhados.

### 9.1 `pentest.scan`
**Descrição**: Scan de vulnerabilidades (Nmap, Nikto)
**Uso**: `POST /tools/pentest.scan/run`
**Body**: `{"target": "10.20.0.90", "type": "quick"}`
**Retorna**: Portas abertas, serviços, possíveis vulnerabilidades
**Fontes**: Nmap, Nikto (instalados no Servidor-2)

### 9.2 `pentest.exploit`
**Descrição**: Testar exploits específicos (com cuidado)
**Uso**: `POST /tools/pentest.exploit/run`
**Body**: `{"target": "10.20.0.90", "exploit": "CVE-2021-44228", "safe_mode": true}`
**Retorna**: Resultado do teste (sem causar dano)
**Fontes**: Metasploit, scripts customizados

### 9.3 `pentest.report`
**Descrição**: Gerar relatório de pentest
**Uso**: `POST /tools/pentest.report/run`
**Body**: `{"scan_id": "uuid", "format": "pdf"}`
**Retorna**: Relatório em PDF/Markdown
**Fontes**: Dados do scan, templates

### 9.4 `pentest.wordlists`
**Descrição**: Gerenciar wordlists (passwords, subdomains)
**Uso**: `GET /tools/pentest.wordlists/run`
**Retorna**: Wordlists disponíveis, tamanho
**Fontes**: /usr/share/wordlists, custom lists

---

## 📊 Priorização de Implementação

### Fase 1 (Imediata - 1 semana)
1. `network.hosts` - Essencial para descoberta de rede
2. `infra.containers` - Visibilidade dos serviços
3. `logs.errors` - Detecção rápida de problemas
4. `ai.models` - Otimização de uso de IA

### Fase 2 (Curto prazo - 2 semanas)
5. `security.certificates` - Prevenção de expiração
6. `automation.n8n` - Integração com workflows
7. `learn.notes` - Aproveitar o segundo cérebro
8. `comm.notifications` - Alertas proativos

### Fase 3 (Médio prazo - 1 mês)
9. `pentest.scan` - Segurança ofensiva controlada
10. `infra.disks` - Monitoramento de saúde
11. `ai.metrics` - Otimização de custos
12. `logs.audit` - Compliance

### Fase 4 (Longo prazo - 2+ meses)
13. Ferramentas restantes (18 ferramentas)

---

## 🔐 Considerações de Segurança

### Princípios
1. **Read-only por padrão**: Todas as ferramentas são somente leitura, exceto quando explicitamente necessário
2. **Consentimento explícito**: Ferramentas de ataque requerem confirmação dupla
3. **Logs detalhados**: Toda execução é logada com timestamp, usuário, parâmetros
4. **Rate limiting**: Prevenção de abuso (10 req/min para ferramentas críticas)
5. **Network isolation**: Apenas IPs privados permitidos em integrações

### Auditoria
- Todas as execuções são registradas em `agent_zero.executions` (PostgreSQL)
- Logs estruturados (JSON) sem segredos
- Rotação automática de logs (30 dias)
- Alertas para execuções suspeitas

---

## 💡 Benefícios Esperados

### Redução de Tokens em APIs Pagas
- **Estimativa**: 60-70% das consultas podem ser respondidas localmente
- **Mecanismo**: Agent Zero consulta ferramentas locais antes de delegar para API externa
- **Economia**: ~$50-100/mês (baseado em uso atual)

### Prevenção de Vazamento de Dados
- **Mecanismo**: Private Connections com DPAPI + validação rigorosa de URLs
- **Resultado**: Dados privados nunca saem do homelab sem autorização explícita

### Melhoria na Produtividade
- **Tempo economizado**: ~2h/dia (automação de tarefas repetitivas)
- **Exemplos**: 
  - "Qual o status do backup?" → `infra.backup` (resposta em 1s)
  - "Há erros críticos?" → `logs.errors` (resposta em 2s)
  - "Resuma esta nota" → `learn.summarize` (resposta em 5s)

---

## 📝 Próximos Passos

1. **Aprovar proposta**: Revisar e priorizar ferramentas
2. **Implementar Fase 1**: 4 ferramentas essenciais (1 semana)
3. **Testes**: Validar com dados reais
4. **Documentação**: Atualizar README e criar guias de uso
5. **Deploy**: Ativar no Agent Zero em produção

---

**Autor**: OpenCode Agent  
**Data**: 2026-02-11  
**Status**: Proposta para aprovação
