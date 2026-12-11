# Verificação de repetição, contexto e consumo local — 01/11/2026

## Conclusão

Atualização posterior desta mesma data: [objetivos e medições](OBJETIVOS-E-MEDICOES.md) acrescenta checkpoints por objetivo, deduplicação de propostas ao retomar e contagens/tempos de inferência. A auditoria abaixo conserva o estado observado na sua execução; não havia então essa instrumentação. Continuam sem prova a taxa de acerto de KV cache e o controlo global de GPU.

O projeto tem travas úteis e foram corrigidas falhas de retrabalho. Não está comprovadamente livre de desperdício de inferência, nem possui um limite rígido global de GPU/VRAM. Memória persistente, contexto do modelo, cache de inferência e idempotência são mecanismos diferentes.

## O que foi verificado

| Tema | Evidência no código e resultado |
| --- | --- |
| Repetição infinita do laço | Limites de 8 chamadas ao modelo, 3 leituras e 2 propostas; 2 correções de protocolo antes de falhar. Prazo de 90 segundos para novos passos. |
| Repetição de uma consulta | Antes podia executar a mesma consulta até atingir o limite. Agora o mesmo identificador de ferramenta no mesmo pedido interrompe o laço antes de nova execução e de outra inferência. O primeiro resultado já permanece no contexto desse pedido. |
| Propostas iguais | Duplicação por ferramenta/intervalo é interrompida mesmo se o modelo mudar o motivo. Não se executa uma escrita no laço. |
| Aprovação de escrita | A mesma tarefa decidida não pode executar novamente por outra aprovação. Agendas incertas ficam pausadas até revisão; reservas de ocorrência são atómicas. Isto não é idempotência universal por objetivo/recurso entre pedidos diferentes. |
| Memória de sessão | Conversas/mensagens e tarefas persistem em SQLite. O contexto consulta as últimas 12 mensagens, até 12 000 caracteres de histórico. Não carrega automaticamente toda a conversa nem toda a história de execuções. |
| Memória de longo prazo | Busca local no índice e leitura de até três excertos de 2 000 caracteres; sem modelo externo. Não é necessária uma base vetorial para haver persistência. Não há resumo automático persistente de todas as conversas. |
| Contexto de inferência | Ollama recebe num_ctx=8192. O laço tem limite serializado de 32 000 caracteres; o adaptador passa a recusar texto acima de 32 000 caracteres para todos os consumidores. Caracteres não equivalem a tokens e isto não garante que todo o conteúdo caiba sem truncamento no servidor. |
| Streaming | Corrigida a duplicação do pedido atual: antes era persistido e lido como histórico antes de ser acrescentado novamente. Agora é montado o contexto antes de gravar o pedido. |
| Conclusão de streaming | Fim de ligação sem done=true passa a falha. Pacotes inválidos, erro do servidor e saída acima de 24 000 caracteres (incluindo thinking) encerram a ligação; texto parcial não é gravado como resposta concluída. |
| Tempo de streaming | Prazo de 180 segundos, reavaliado ao receber pacotes. Timeout de leitura também existe. Não é interrupção rígida ao milissegundo: uma leitura bloqueada pode ultrapassar o prazo antes de devolver controlo. |
| Cancelamento | Cancelamento cooperativo no streaming, antes de enviar e entre pacotes. Não prova interrupção imediata do processamento no Ollama. Chat síncrono e laço não passam a ter cancelamento remoto nesta entrega. |
| Novas tentativas de transporte | Só se repete timeout de estabelecimento de ligação. Uma ConnectionError genérica pode ocorrer depois de o servidor iniciar trabalho e já não causa reenvio automático. |
| Temperatura e raciocínio | Decisões estruturadas no perfil rápido de ferramentas usam temperatura 0.2 e raciocínio desligado. O perfil de raciocínio explicitamente ligado mantém a configuração própria. Baixa temperatura não substitui validação nem prova maior precisão. |
| Concorrência | Chat e análise de imagem partilham uma trava de geração no processo. Não há coordenação global de todas as aplicações, processos Ollama, voz, transcrição e GPU. |

## Correções de segurança e privacidade

Decisões do modelo passam a exigir uma única operação de topo; campos inesperados, intervalo de agendamento de tipo incorreto e motivo não textual são recusados. Evita reinterpretar um pedido ambíguo como outra ação. Não foi acrescentado shell, destino de rede, permissão de escrita ou fallback externo.

A deduplicação é transitória e restrita ao pedido atual. Não grava prompts num cache global, não mistura perfis nem envia notas a terceiros. Não se reutiliza silenciosamente telemetria de pedidos antigos como se fosse atual. Dados de fontes continuam a ser tratados como dados não confiáveis.

O limite de texto não inclui bytes das imagens, que têm validação própria no módulo de observação. Não é um limitador físico de VRAM ou de energia. Saída de erro permanece genérica; os novos testes não usam rede, modelos reais ou GPU.

## O que ainda não pode ser declarado

- Não foi demonstrada taxa de acerto/reutilização do KV cache. keep_alive=2m mantém o modelo carregado por algum tempo; não é prova de que o histórico não seja reprocessado.
- Não há deduplicação semântica global entre mensagens ou entre tarefas com identificadores diferentes. Novo pedido pode gerar nova proposta; nova aprovação é uma decisão do utilizador.
- Não há um controlador global de orçamento de VRAM, potência ou interrupção forçada da inferência. Outras aplicações podem usar a mesma GPU.
- Não foram medidos tokens processados, energia ou desempenho com contextos longos neste ensaio. Inferir economia percentual a partir dos testes seria incorreto.
- Aumentar contexto, instalar base vetorial ou reduzir temperatura, isoladamente, não garante menos repetições. Um resumo também pode omitir decisões importantes. As travas do servidor são necessárias independentemente do modelo.

## Verificação

52 testes afetados passaram inicialmente. Suíte completa: 324 testes passaram; após a validação adicional de pacotes de streaming e raciocínio oculto, os 22 casos específicos de eficiência passaram. Permanecem avisos de descontinuação de dependências, sem falhas observadas nesses testes.

Testes novos cobrem consulta/proposta repetida, decisões ambíguas, mensagem atual enviada uma vez, fim prematuro de streaming, cancelamento antes da inferência, limite de duração/saída, erro de transporte sem repetição e temperatura do perfil de ferramentas. São evidências de contratos do código, não medição de comportamento geral do Qwen.

Na observação pontual desta sessão: Ollama sem modelos carregados; NVIDIA RTX 3060 com 12 288 MiB totais, 1 112 MiB usados e 2% de utilização. Não havia sinal de inferência persistente nesse instante. Não é prova de ausência de loops em qualquer momento ou origem; memória ocupada também não equivale a processamento ativo.

Backup SQLite consistente antes de atualizar os serviços. Nenhum modelo real foi invocado para a auditoria, nenhum script do agente foi executado e nenhuma integração externa foi ativada.

## Referências

- Código: core/agent_loop.py, core/local_model.py, core/routers/chat.py, core/memory.py, core/agent_tasks.py e core/agent_schedules.py.
- [Ollama Chat API](https://docs.ollama.com/api/chat): parâmetros de contexto/geração, keep_alive e confirmação done.
- [Ollama FAQ](https://docs.ollama.com/faq): contexto e residência do modelo em memória.
- [Ollama Modelfile](https://docs.ollama.com/modelfile): parâmetros de amostragem. A aplicação de 0.2 neste perfil é escolha de implementação, não resultado de benchmark comparativo.
