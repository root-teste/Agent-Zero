# Passagem para implementação — Agente Zero

Data: 01/11/2026. Estado: especificação proposta, não implementação nem autorização de implantação.

## Instrução mais recente do proprietário

Por enquanto, apenas pensar, desenhar e documentar melhorias. Outro modelo especialista em código fará a implementação. Não alterar código, dependências, configuração operacional ou serviços durante esta fase; não criar agentes/tarefas no Paperclip. Esta instrução substitui os pedidos anteriores para continuar implementando. A existência deste pacote não autoriza um executor futuro a começar sem o pedido correspondente do proprietário.

## Como usar este pacote

Entrega seguinte autorizada em 02/11/2026: [monitores privados](MONITORES-PRIVADOS.md). Configuração/revogação/interface para 13 monitores HTTP sem credenciais, overview local e diagnóstico TLS Wazuh. Catálogo atual 33 disponíveis, 13 monitores por configurar e cinco ações ainda bloqueadas. Suíte completa 396 aprovados e 20 dirigidos após a última adição de teste. CA local agora é analisada corretamente; não é a CA validada da API Wazuh, que continua com erro de confiança. API externa desligada.

Revisão posterior das ferramentas em 02/11/2026: [matriz das 40 ferramentas](REVISAO-40-FERRAMENTAS.md). Foram corrigidos e autorizados 21 adaptadores; 19 continuam bloqueados por escopo/permissões/TLS/efeitos em falta. Catálogo total 32 autorizados, não necessariamente com todas as dependências disponíveis. Suíte completa 377 aprovações e 17 testes dirigidos após ajuste final. Resumo/cartões foram exercitados com Ollama real e conteúdo fictício; API externa permanece desligada.

Atualização posterior em 02/11/2026: o proprietário autorizou corrigir e reiniciar. As correções entregues estão em [CORRECOES-2026-11-02.md](CORRECOES-2026-11-02.md): credenciais migradas, catálogo protegido e isolamento dos testes; suíte completa 361 aprovados e 34 testes dirigidos após ajuste final. Não assumir que os conectores legados estão ativos: permanecem indisponíveis até revisão individual. A aprovação não habilita fornecedor externo nem a integração Paperclip.

Atualização 02/11/2026: ler primeiro [revisão atual](REVISAO-2026-11-02.md). A suíte atual apresentou 349 aprovados e quatro falhas; a referência de 353 abaixo é histórica. Credenciais literais, classificação/argumentos do catálogo e isolamento dos testes passam à frente de P0-01/P0-02. Antes de fornecer código a um modelo remoto, preparar cópia sem segredos; os ficheiros completos de integração não devem ser presumidos partilháveis.

1. Ler `AGENTS.md` e este documento.
2. Ler [contratos e arquitetura](ESPECIFICACAO-ORQUESTRADOR.md).
3. Trabalhar por incremento segundo o [backlog com critérios de aceitação](BACKLOG-ORQUESTRADOR.md).
4. Consultar [estado já entregue](ORQUESTRACAO-LOCAL.md), sem confundir documentos históricos com comportamento atual.

Este pacote contém apenas requisitos técnicos genéricos e exemplos sintéticos. Não necessita de notas privadas para ser implementado. Não enviar o repositório inteiro, histórico de chat, ficheiros `.env`, logs, dados operacionais ou segundo cérebro ao modelo externo. A descrição local dos agentes por projeto continua no segundo cérebro e não faz parte do pacote partilhável. Um modelo remoto com ferramentas não deve ter acesso irrestrito ao workspace pessoal; o utilizador pode fornecer apenas os ficheiros técnicos necessários num ambiente isolado.

## Linha de base conhecida

Na etapa anterior foram reportados 353 testes aprovados, sete avisos de descontinuação, backup íntegro e serviços reiniciados com API/interface HTTP 200 e autenticação HTTP 401 sem chave. É evidência histórica desta sessão, não resultado que um executor futuro possa apresentar como recém-medido. Não houve nova execução de testes nesta fase exclusivamente documental.

O checkout contém muitas alterações anteriores e ficheiros não rastreados. O especialista deve inventariar e preservar o trabalho existente; não fazer reset, limpeza, checkout global nem assumir que o HEAD contém a aplicação atual. Criar uma cópia de trabalho explícita com os ficheiros necessários antes de operações de risco; não copiar bases e segredos para Git.

Componentes já existentes:

| Área | Ficheiros principais | Limite atual |
| --- | --- | --- |
| Encaminhamento | `core/orchestration.py`, `core/routers/orchestration.py` | Política consultiva, não decomposição automática de objetivos |
| Objetivos | `core/objectives.py`, `core/routers/objectives.py`, `core/models.py` | Objetivo e checkpoints; não há grafo persistente de tarefas multiagente |
| Chat/ferramentas | `core/routers/chat.py`, `core/agent_loop.py` | Laço local limitado; respostas não equivalem a efeitos confirmados |
| Inferência/consumo | `core/local_model.py`, `core/inference_metrics.py` | Medições locais; não há livro financeiro com reserva transacional |
| Delegação pública | `core/delegation.py`, `core/public_agent.py`, `core/routers/delegation.py` | Catálogo fechado, hash, aprovação, envio desativado e sem retry incerto |
| Paperclip | `core/paperclip_bridge.py` | Prévia offline; não há transporte, sincronização ou reconciliação |
| Interface | `web/objectives_panel.py`, `web/panels.py`, `web/app.py` | Espera/revisão e prévia local; não é painel multiagente completo |

Testes relevantes: `tests/test_orchestration.py`, `tests/test_orchestration_integration.py`, `tests/test_objectives_and_metrics.py`, `tests/test_delegation.py`, `tests/test_internal_reliability.py`, `tests/test_loop_efficiency.py`, `tests/test_no_info_leak.py` e testes de interface existentes.

## Invariantes que o especialista deve preservar

- Dados privados, internos ou de classificação desconhecida permanecem locais. Resumos e pseudonimização não autorizam exportação.
- Modelo não concede permissões, altera classificação nem autoriza a própria execução.
- API externa e ligação de trabalho Paperclip permanecem desligadas. Escolha de fornecedor, credenciais e primeira chamada real são decisões posteriores.
- Rotinas conhecidas usam código; raciocínio privado usa modelo local ou aguarda. Sem fallback externo automático.
- Aprovação corresponde a ação/pacote exato, escopo, validade e versão; não se transfere para uma nova ação.
- Escrita com resultado incerto exige reconciliação; não repetir para descobrir se funcionou.
- Reinício não retoma objetivos privados automaticamente.
- Estado remoto ou texto de agente não pode declarar por si só conclusão verificada.
- Não prometer isolamento de rede, sandbox, privacidade universal ou execução exatamente uma vez sem evidência correspondente.

## Ordem recomendada para o primeiro pedido de implementação

Solicitar apenas P0-01 e P0-02 do backlog: tipificar falhas/esperas e tornar durável a proposta antes de continuar a inferência. Pedir revisão dos contratos e testes de falha antes de ampliar a implementação. Em seguida, consolidar concorrência e transições de estado. Só depois acrescentar tarefas/dependências, recursos, orçamento e ponte Paperclip.

## Entrega esperada do especialista

Por incremento: problema e comportamento final; ficheiros alterados; invariantes preservadas; testes efetivamente executados; limitações; compatibilidade/migração; plano de recuperação. Não declarar implantação, testes, benchmark ou ligação real sem ter feito e observado. Não fazer commit/push/publicação ou reinício operacional apenas porque os testes passaram; a autorização vigente para a etapa deve ser verificada.

## Texto para iniciar o trabalho futuro

> Analisa primeiro AGENTS.md, docs/HANDOFF-IMPLEMENTACAO.md, docs/ESPECIFICACAO-ORQUESTRADOR.md e docs/BACKLOG-ORQUESTRADOR.md. Não consultes o segundo cérebro nem dados operacionais. Confirma a linha de base no código disponível e identifica conflitos de contrato. Quando eu autorizar implementar, começa apenas pelo incremento indicado, preserva alterações existentes e testa com dados sintéticos. Mantém API externa e Paperclip desligados. Distingue proposta, execução e resultado verificado; não amplie permissões para fazer um teste passar. Entrega um resumo do que mudou, evidências e pendências.
