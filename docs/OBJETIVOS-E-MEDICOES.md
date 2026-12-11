# Objetivos persistentes e medições locais — 01/11/2026

## Entrega

O laço de ferramentas passa a guardar um objetivo privado, um plano operacional curto, critério de conclusão e checkpoints. É possível retomar o mesmo objetivo no chat sem recriar propostas já registadas. O adaptador Ollama guarda contagens e tempos, quando fornecidos pelo servidor, sem copiar conteúdo para telemetria. Migração aditiva: revisão 7, sobre a revisão 6 das integrações privadas.

## Utilização na interface

No Canal privado, o seletor **Objetivo do próximo pedido com ferramentas** permite criar um novo objetivo ao enviar ou continuar um dos objetivos existentes. Só tem efeito quando se ativa a utilização de ferramentas. Um pedido normal/streaming não retoma silenciosamente um objetivo.

Em **Objetivos, checkpoints e consumo local**, é possível preparar previamente um objetivo com critério de conclusão próprio, consultar plano/checkpoints/consumo e confirmar conclusão ou cancelamento. Um objetivo preparado não começa a executar: é necessário selecioná-lo e enviar uma nova mensagem com ferramentas. Não há uma execução automática ao criar ou ao arrancar.

Os pedidos que usam o conector direto Wazuh, sem entrar no laço do modelo, mantêm a resposta determinística anterior; não criam um objetivo automaticamente. Consultas sem modelo não são registadas como inferência. O perfil Laboratório continua sem objetivos/ferramentas do núcleo.

## Estado, plano e conclusão

Estados: ready, running, answered, awaiting_approval, needs_review, interrupted, completed e cancelled. **Answered significa resposta gerada; não significa objetivo concluído.** A conclusão é declaração explícita do proprietário, com nota e confirmação do critério. O servidor recusa concluir se uma proposta ligada estiver pendente, em execução, falhada, incerta ou indisponível. Rejeições/cancelamentos ficam explícitos; o proprietário decide se ainda satisfazem o critério.

O plano é um modelo operacional fixo e não uma decomposição semântica automática: recolher evidência permitida; responder ou propor uma ação; aguardar aprovação/verificação. Os orçamentos de cada pedido continuam a ser impostos pelo servidor: 8 chamadas, 3 leituras, 2 propostas e 90 segundos para novos passos. Não há um orçamento global de tokens por objetivo nesta entrega.

O histórico de checkpoints aceita até 200 registos. Antes de continuar é reservado espaço para todos os possíveis checkpoints desse pedido, evitando criar uma proposta sem espaço para a referenciar. Leituras guardam identificador, data e estado da consulta; não guardam o resultado bruto. Propostas guardam identificador da tarefa/agenda. Os registos são privados, não logs públicos.

Ao continuar, o modelo recebe o objetivo original, o critério e os oito checkpoints mais recentes, incluindo estado atual das propostas aí referenciadas. Estes são dados não confiáveis e históricos, não novas instruções nem prova de telemetria atual. A proteção contra repetir propostas consulta **todos** os checkpoints do objetivo, não apenas os oito enviados ao modelo. Propostas da mesma ferramenta/intervalo não são recriadas nesse objetivo, mesmo depois de decididas; uma ação nova requer um objetivo novo e aprovação própria.

Leituras podem ser recolhidas de novo num novo pedido para validar o estado atual. Não há cache global de telemetria nem reaproveitamento silencioso de resultados antigos como se fossem atuais. O plano/checkpoints não substituem a memória completa nem um resumo automático da conversa.

Uma falha conserva checkpoints e deixa o objetivo por rever. Ao arrancar, objetivos running passam a interrupted e **não retomam execução**. Um novo pedido explícito é necessário. Cancelar um objetivo não cancela tarefas ou agendas já aprovadas; esses controlos continuam separados. Apagar uma conversa remove os objetivos e medições associados; isto não amplia o comportamento anterior de tarefas/agendas independentes.

O estado mostrado é o checkpoint do último pedido. A interface também mostra o estado atual das propostas recentes, e todas as referências são verificadas novamente antes de confirmar conclusão. Não se declara recuperação automática de um serviço.

## Medições

Cada chamada ao adaptador pode registar: modelo configurado, associação opcional a objetivo/conversa, resultado limitado a done/failed/budget/cancelled/length, modo streaming, tentativas de transporte, tempo de parede, prompt_eval_count/eval_count e durações de avaliação fornecidas pelo Ollama.

Uma chamada ao adaptador pode falhar antes de enviar inferência; **calls não equivale a execuções de GPU**. transport_attempts distingue tentativas de envio, mas não prova que houve geração. Um timeout de ligação pode originar a segunda tentativa já permitida. A contagem de saída é a reportada pelo Ollama, não inferida do texto visível; pode incluir raciocínio conforme a implementação do servidor.

Prompts, respostas, nomes de ficheiros, imagens, credenciais, erros e hashes de conteúdo não são guardados nesta tabela. O modelo é o identificador configurado, não um valor arbitrário devolvido pelo servidor. Metadados de inferência também são privados.

As consultas agregam as **últimas 500 chamadas** do escopo escolhido, não toda a vida do sistema. Totais de tokens incluem apenas amostras informadas; se nenhuma tiver contagem, o valor é null, não zero. A interface mostra quantas amostras contribuíram. Falha ao guardar medição não provoca nova inferência; um contador de falhas da instância alerta para totais possivelmente incompletos. Não se medem energia, ocupação de VRAM ou taxa de acerto de KV cache.

As linhas persistem no banco até remoção da conversa ou política de retenção própria futura. O limite de 500 é da consulta, não exclusão automática. Modelos chamados fora de uma conversa podem ter medição sem associação a conversa, por exemplo análise de imagem ou cliente local compatível. Esses registos não são removidos ao apagar outra conversa.

## API e segurança

- GET/POST /objectives; GET /objectives/{id}; POST /objectives/{id}/complete ou /cancel.
- POST de criação exige conversation_id, goal e criterion; não executa o objetivo.
- Retoma pelo chat com use_tools=true e objective_id pertencente à mesma conversa.
- Decisão de fecho exige verified=true de tipo booleano real e note de 5–500 caracteres após aparar espaços. Campos extra são recusados.
- GET /inference-metrics aceita filtro conversation_id e devolve agregados privados.

As rotas herdam chave API obrigatória e respostas sem cache; têm limites de pedidos, paginação limitada e erros genéricos. SQL é parametrizado. Transições de execução/fecho são condicionais e atómicas; um objetivo em curso não pode ser fechado ou iniciado outra vez. A auditoria regista apenas a operação e o identificador, sem texto do objetivo ou nota.

Não há fornecedor externo, destino de rede, execução de script ou nova autorização de escrita no sistema. A confirmação humana não é verificação criptográfica ou automática do resultado. As ferramentas existentes continuam sujeitas ao catálogo e aprovações anteriores. Não há contenção global de rede nem isolamento novo do executor.

## Verificação

Casos sintéticos verificam checkpoints, interrupção sem reexecução, retoma e deduplicação persistente, limites de checkpoints, confirmação humana, propostas pendentes, fronteiras entre conversas/perfis, métricas sem conteúdo, valores desconhecidos, falha de persistência, streaming entre contextos de threads, remoção associada à conversa, interface e migração aditiva preservando conversas. Nenhum modelo real, servidor Wazuh ou fornecedor externo é necessário nesses testes. O resultado da suíte e da atualização local é registado na documentação de direção e no segundo cérebro.

Verificação final: 340 testes da suíte completa passaram; após o ajuste do objetivo original na retoma, 21 testes afetados passaram. Migração 6 → 7 validada em cópia sintética e na instância local, com preservação das contagens das 17 tabelas existentes e integridade SQLite confirmada. Verificações HTTP e fluxo sintético de objetivo feitos sem inferência real.
