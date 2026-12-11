# Guia de Migração v0.4.0 → v0.5.0

## 🎯 Mudanças Principais

### 1. Streaming SSE no Chat
- **Novo**: Geração em tempo real com `stream: true`
- **Novo**: Cancelamento com `POST /chat/conversations/{id}/cancel`
- **Compatibilidade**: Modo síncrono continua disponível (padrão)

### 2. Paginação no Histórico
- **Mudança**: `GET /chat/conversations/{id}` agora aceita `limit` e `before`
- **Padrão**: 50 mensagens por página, máximo 200
- **Compatibilidade**: Limite antigo (100) ainda funciona

### 3. Rate Limiting
- **Novo**: 10 mensagens/minuto no chat
- **Novo**: 120 pedidos/minuto em endpoints gerais
- **Resposta**: HTTP 429 com `retry_after_seconds`

### 4. Novas Ferramentas
- `process.status` — Memória e uptime do processo
- `network.status` — Configuração de rede da API
- `time.status` — Hora UTC e timezone
- `config.status` — Flags de configuração (sem segredos)
- `backup.status` — Lista de backups
- `backup.create` — Criar backup manual

### 5. Backup Automático
- **Novo**: Backup criado no arranque do serviço
- **Local**: `%LOCALAPPDATA%/AgentZero/backups`
- **Rotação**: Mantém 7 backups mais recentes
- **Verificação**: `PRAGMA quick_check` após criação

### 6. Logs Estruturados
- **Novo**: `core/logging_config.py` com auditoria
- **Formato**: JSON-like com timestamp, nível, módulo
- **Redação**: Segredos mascarados automaticamente
- **Configuração**: `LOG_LEVEL=INFO` (padrão)

### 7. Diagnóstico Completo
- **Novo**: `GET /diagnostics` com estado completo
- **Inclui**: Config, sistema, processo, storage, jobs, backups
- **Uso**: Monitorização externa e health checks

## 🔄 Migração de Código

### Cliente HTTP
```python
# v0.4.0 (síncrono)
response = requests.post(
    f"{API_URL}/chat/conversations/{conv_id}/messages",
    json={"content": "Olá", "use_memory": True},
    timeout=190
)
data = response.json()

# v0.5.0 (streaming opcional)
response = requests.post(
    f"{API_URL}/chat/conversations/{conv_id}/messages",
    json={"content": "Olá", "use_memory": True, "stream": True},
    stream=True
)
for line in response.iter_lines():
    if line:
        event = json.loads(line.decode().replace("data: ", ""))
        if event["type"] == "chunk":
            print(event["content"], end="", flush=True)
        elif event["type"] == "done":
            break
```

### Paginação
```python
# v0.4.0
messages = requests.get(f"{API_URL}/chat/conversations/{conv_id}").json()

# v0.5.0
page1 = requests.get(f"{API_URL}/chat/conversations/{conv_id}?limit=50").json()
if page1["has_more"]:
    page2 = requests.get(
        f"{API_URL}/chat/conversations/{conv_id}?limit=50&before={page1['next_before']}"
    ).json()
```

### Cancelamento
```python
# v0.5.0 — Cancelar geração em curso
requests.post(
    f"{API_URL}/chat/conversations/{conv_id}/cancel",
    headers={"x-api-key": API_KEY}
)
```

## ⚠️ Breaking Changes

### Nenhum breaking change crítico
- Todos os endpoints existentes continuam funcionais
- Novos parâmetros são opcionais
- Respostas antigas ainda são válidas

### Deprecações
- `GET /chat/conversations/{id}` sem `limit` usa padrão 50 (era 100)
- Resposta de histórico agora é `{messages, has_more, next_before, count}` (era lista direta)

## 🧪 Testes

```bash
# Executar suíte completa
python -m pytest -q

# Testes específicos da v0.5.0
python -m pytest tests/test_chat_advanced.py -v
python -m pytest tests/test_tools_expanded.py -v
python -m pytest tests/test_rate_limiter.py -v
python -m pytest tests/test_backup.py -v
python -m pytest tests/test_logging.py -v
```

## 📝 Changelog

### v0.5.0 (2026-11-01)
- ✨ Streaming SSE no chat com cancelamento
- ✨ Paginação no histórico de conversas
- ✨ Rate limiting por cliente (10 msg/min chat, 120 req/min geral)
- ✨ 6 novas ferramentas de diagnóstico
- ✨ Backup automático no arranque + manual
- ✨ Logs estruturados com auditoria
- ✨ Endpoint `/diagnostics` para monitorização
- ✨ Deleção de conversas (`DELETE /chat/conversations/{id}`)
- 🔒 Headers de segurança: `Cache-Control`, `X-Content-Type-Options`
- 📝 Documentação expandida com exemplos

### v0.4.0 (2026-11-01)
- Fiabilidade interna: snapshots, reservas, reconciliação
- Ferramentas locais: system, storage, memory, wazuh
- Delegação pública controlada
- Perfis de conversa (general/lab)

## 🐛 Troubleshooting

### Rate limit excedido
```
HTTP 429 — Limite de mensagens excedido
{"error": "Limite de mensagens excedido", "retry_after_seconds": 45}
```
**Solução**: Aguardar o tempo indicado ou implementar backoff exponencial.

### Streaming não funciona
**Verificar**:
1. Cliente suporta SSE?
2. `stream: true` no payload?
3. Timeout adequado (mínimo 180s)?

### Backup falha
**Verificar**:
1. Permissões de escrita em `%LOCALAPPDATA%/AgentZero/backups`?
2. Banco SQLite não está corrompido?
3. Espaço em disco suficiente?

### Cancelamento não funciona
**Verificar**:
1. Geração ainda está ativa? (não terminou)
2. `conversation_id` correto?
3. Endpoint `/cancel` chamado com método POST?

## 📚 Recursos

- [Documentação completa](README.md)
- [Fiabilidade interna](FIABILIDADE-INTERNA.md)
- [Delegação e ferramentas](DELEGACAO-E-FERRAMENTAS.md)
- [Análise do projeto](../../../analise-2026-11-01/LEIA-PRIMEIRO.md)
