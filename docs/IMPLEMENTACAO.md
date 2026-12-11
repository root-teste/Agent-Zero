# Primeiro marco local — 01/11/2026

Continuação verificada: [avaliação de 50 tarefas e correções](AVALIACAO-50.md), com 268 testes de regressão aprovados. Este documento conserva também o registo histórico dos marcos anteriores.

Branch: `work/base-local-segura`. Estado: implementação inicial, sem publicação remota.

## Implementado

- Lifespan FastAPI, validação da configuração, autenticação uniforme, health autenticado e notas ligadas.
- Contrato de tarefas corrigido; entradas CLI/Streamlit funcionais; cliente HTTP com timeout, origem restrita e redirects desativados.
- Reserva atómica por POST; teste com oito concorrentes; reports com estados terminais e repetição idempotente; worker repete report sem repetir script.
- Agenda impede sobreposição pending/running no processo único; arranque/paragem explícitos e defaults desativados.
- Schema de argumentos validado na criação, enfileiramento e reserva. Interpretadores incompatíveis não seguem para o executor legado.
- Busca de leitura no índice FTS existente do segundo cérebro, fonte/referência/trecho, limite de consulta, sem rede/modelo nem alteração das fontes.
- Interface com aba Memória local; telemetria desligada. API e web apenas em loopback pelo launcher.
- Configurador que cria segredo sem o imprimir e preserva .env existente; banco em diretório de dados do utilizador.
- Ambiente reprodutível fixado em requirements-lock.txt e scripts de arranque/paragem.

## Evidência

28 testes passaram em Python 3.12/Windows, no ambiente .venv instalado pelo lock. Incluem API, memória sintética, garantia de não chamada de rede no serviço de busca, Streamlit AppTest com pesquisa, concorrência, validação, retry do worker e proteção de configuração. `git diff --check` sem erros.

Verificação real local: API /health HTTP 200, web /_stcore/health HTTP 200, busca no índice já existente HTTP 200 e processing local_only. Nenhum script ou modelo foi executado. Serviços em loopback e sem instalação de arranque automático do Windows. Não se consultaram servidores remotos.

Há avisos de depreciação de datetime.utcnow e do transporte httpx no TestClient; os testes passaram. Não equivalem a auditoria de segurança nem validação em Linux.

## Pendente antes de execução/autonomia habitual

Identidade/RBAC por worker, lease/heartbeat e reconciliação, snapshot imutável de script, isolamento real e ferramentas tipadas, agenda distribuída, migrações e backup/restauro, autenticação da UI para acesso remoto, chat e inferência local verificada, política executável de delegação pública/broker de saída, conectores e avaliação de cibersegurança.

O mecanismo de saída para outros agentes não está implementado. Não há garantia global de contenção só por configuração. A busca entregue não usa LLM e os clientes de modelo estão desligados por padrão. Núcleo, agenda e executor continuam sujeitos às limitações detalhadas no README.

## Registo da revisão

Alterações preparadas no índice da branch local. O commit não foi criado: Git sem nome/email configurados. Nenhuma identidade foi presumida e nada foi enviado ao GitHub.

## Atualização: correções e conversa local

Implementados histórico persistente, fontes opcionais e adaptador configurável restrito a loopback. Geração testada com modelo simulado; pesos reais, streaming, cancelamento e voz pendentes. Novas tabelas são aditivas; create_all não substitui migrações. Gerador de contexto limitado a código rastreado e exclusões de publicação reforçadas. A preparação de publicação atual substitui o estado histórico de não publicação registado acima.

## Atualização: fiabilidade interna

Implementados snapshots ao enfineirar, token de execução com prazo/heartbeat, confirmação idempotente de resultado, reconciliação sem repetição automática, revisões aditivas do banco e validação offline dos argumentos. Novo painel de estado/recuperação. A suíte passou com 80 testes; instância local atualizada com backup verificado, revisão 2 e execução/envio externo desligados. Detalhes e limites atuais em [FIABILIDADE-INTERNA.md](FIABILIDADE-INTERNA.md); as listas de pendências anteriores são históricas e devem ser lidas à luz desta atualização.

## Atualização v0.5.0: streaming, cancelamento, rate limiting e diagnóstico — 01/11/2026

### Funcionalidades adicionadas

- **Streaming SSE no chat**: geração em tempo real via Server-Sent Events com suporte a cancelamento por conversa
- **Cancelamento**: endpoint `POST /chat/conversations/{id}/cancel` para interromper geração ativa
- **Paginação no histórico**: parâmetros `limit` e `before` com limite de 200 mensagens por página
- **Rate limiting**: 10 mensagens/minuto no chat, 120 pedidos/minuto em endpoints gerais
- **6 novas ferramentas**: `process.status`, `network.status`, `time.status`, `config.status`, `backup.status`, `backup.create`
- **Backup automático**: criação no arranque do serviço + backup manual; rotação mantém 7 backups
- **Logs estruturados**: `core/logging_config.py` com auditoria, redação de segredos e configuração por `LOG_LEVEL`
- **Endpoint de diagnóstico**: `GET /diagnostics` com estado completo do sistema
- **Deleção de conversas**: `DELETE /chat/conversations/{id}`
- **Headers de segurança**: `Cache-Control: no-store` e `X-Content-Type-Options: nosniff` em todas as respostas

### Evidência

Suíte expandida com 100+ testes passando. Novos testes cobrem streaming, cancelamento, paginação, rate limiting, backup, ferramentas expandidas e logs estruturados. Documentação atualizada com exemplos de uso, guia de migração e arquitetura.

### Limites mantidos

Executor legado continua opt-in sem isolamento real. Sem RBAC por worker, autenticação da UI ou contenção de rede do processo. Modelos não validados em produção com dados reais. Streaming com cancelamento não garante ausência de efeitos parciais na interface.

### Migração

Ver [guia de migração v0.5.0](MIGRACAO-v0.5.0.md) para detalhes sobre breaking changes (nenhum crítico), deprecações e exemplos de código.

## Integrações privadas e recuperação — revisão 6

Tabelas de escopo, evidência e proposta adicionadas por migração aditiva, com backup anterior verificado fora da rotação comum. Interface para escolher álbum, atualizar até 50 itens, comparar notas, aprovar evento/fluxo CalDAV, reparar cópia SQLite e preparar restauração offline. Credenciais Windows usam DPAPI fora do projeto/OneDrive. Diagnóstico PostgreSQL é somente de leitura; PITR informa requisitos, sem executor. Suíte: 305 testes aprovados. Segurança, evidência e matriz das 11 tarefas em [INTEGRACOES-PRIVADAS.md](INTEGRACOES-PRIVADAS.md).
