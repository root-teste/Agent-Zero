# Plano de orquestração local e especialista externo

## Orientação vigente — apenas planeamento

Em 01/11/2026, após a etapa 2, o proprietário pediu parar a implementação nesta conversa e preparar melhorias para outro modelo especialista em código. A partir desse pedido, apenas documentação e desenho: sem alterações de código, configuração, serviços ou Paperclip. Ver [pacote de passagem](HANDOFF-IMPLEMENTACAO.md), [especificação](ESPECIFICACAO-ORQUESTRADOR.md) e [backlog verificável](BACKLOG-ORQUESTRADOR.md). As implementações abaixo são histórico entregue antes dessa mudança.

## Etapa 2 — objetivos e prévia Paperclip (01/11/2026)

O chat com ferramentas passa a apresentar encaminhamento privado nos resultados e nos objetivos. Se o modelo não fornecer resposta utilizável antes de checkpoints, o objetivo persiste em `waiting_local_model`. Só retoma por novo pedido explícito; reiniciar não o executa. Havendo checkpoints, fica `needs_review`. A espera bloqueia confirmação de conclusão; cancelamento continua disponível. Não existe fallback externo. Este estado também pode representar resposta inválida do modelo, não apenas falha de rede; não diagnostica hardware ou serviço.

A interface apresenta espera/retoma manual, política local e especialista externo desligado. Falha no envio atualiza o painel de objetivos sem repetir o pedido. Chat simples/streaming continuam locais e não ganham objetivos persistentes nesta etapa.

`POST /orchestration/paperclip/preview` recebe exclusivamente um identificador de delegação pública já existente. Reconstrói/verifica o pacote contra o catálogo, apresenta envelope versionado, chave estável, hash, papel e revisão obrigatória. Não inclui identificadores de objetivos, mensagens, notas ou credenciais. O botão «Ver prévia para Paperclip» no painel Sistema não envia nem aprova o pacote. Envelope não é autorização; não existe adaptador de transporte, sincronização de estados, reserva remota ou fila Paperclip. A chave estável por pacote é apenas base para uma futura deduplicação, não uma garantia de execução única.

Sem novas tabelas/migrações, fornecedores ou credenciais. Novas rotas herdam autenticação e aplicam limite de pedidos. Testes verificam espera/retoma, reinício sem execução, revisão após evidências, rejeição de campos privados, pacote adulterado e interface.

Validação final: 353 testes aprovados, sete avisos de descontinuação. Backup operacional criado com integridade confirmada antes do reinício pelos launchers existentes. API, estado de orquestração e interface HTTP 200; rotas de estado/prévia sem chave HTTP 401. Encaminhamento privado real devolveu `local_model`, sem exportação. Especialista externo/delegação continuam desligados. Interface validada com AppTest, sem inspeção visual em navegador. Nenhum modelo pago, escrita Paperclip, migração ou publicação. Esta etapa é uma integração local incremental, não um gestor multiagente completo.

Decisão do proprietário: 01/11/2026. Preservar dados privados locais e manter a API externa desligada até escolher o fornecedor.

## Responsabilidades

O núcleo local mantém objetivos/checkpoints, permissões, filas, evidências, aprovações e verificação de efeitos. Ferramentas determinísticas vêm primeiro para rotinas conhecidas. Qwen trata linguagem e raciocínio privado quando disponível. Falhas locais não promovem contexto para a nuvem. O especialista externo propõe; nunca recebe credenciais, ferramentas administrativas ou autoridade para executar.

Pedido → política local → ferramenta/modelo → proposta → validação → aprovação quando exigida → execução limitada → verificação.

Privado, interno e desconhecido ficam locais. Resumos, remoção de nomes e pseudonimização não tornam material privado público. A primeira integração externa aceita exclusivamente o catálogo público/sintético revisto no código, reconstruído no servidor e aprovado por hash. Não aceita prompt livre, chat, anexos, referências a notas ou classificações declaradas pelo cliente.

## Etapa 1 implementada

- `GET /orchestration/status`: estado da política, bloqueios e limites; não apresenta segredos.
- `POST /orchestration/route`: decisão consultiva determinística, sem modelo, consulta de memória, rede ou execução. Aceita `kind`: `routine`, `private_reasoning`, `complex_reasoning`; o último aceita `public_task` com tópico/idioma do catálogo existente. Não classifica texto livre automaticamente.
- Rotina aponta para seleção de ferramenta local; raciocínio aponta para modelo local ou espera se desativado. Uma flag de modelo ligado não prova disponibilidade real. Planeamento complexo sem pacote público também fica local.
- Pacote público produz prévia e hash, sempre bloqueado nesta consulta. Preparação/aprovação persistente continuam em `/delegations`; a consulta não cria um job nem significa conclusão.
- Bloqueio global adicional `AGENT_ZERO_ENABLE_EXTERNAL_SPECIALIST=false`, verificado no próprio transporte. Mesmo o canal legado habilitado não ultrapassa esse bloqueio. Nenhuma credencial ou fornecedor foi acrescentado.
- Limites existentes: uma chamada por pacote, 1200 tokens de saída, respostas limitadas e não confiáveis, sem execução/subdelegação e sem repetição automática de resultado incerto.

O chat e as agendas existentes mantêm execução local. O novo encaminhamento é uma base consultável pela API; ainda não substitui o laço de ferramentas nem cria uma fila persistente de espera por modelo. Não há migração ou alteração do banco nesta etapa.

## Próximas etapas e critérios de conclusão

1. Integrar encaminhamento aos objetivos/interface com estados explícitos: espera local, proposta, revisão, concluído e incerto. Testar queda do modelo sem fuga de contexto e sem repetir escritas.
2. Escolher fornecedor e modelo por comparação independente de tarefas públicas/sintéticas; medir conclusão verificada, intervenção, latência e custo. Não usar o conjunto já ajustado como validação independente.
3. Antes de habilitar chamadas pagas: implementar preços versionados, limites de entrada/saída/passos, reserva financeira transacional persistente por objetivo/dia/mês e reconciliação de utilização. Reserva incerta não é libertada automaticamente. Concorrência não pode ultrapassar o teto; falta de preço/contagem bloqueia o envio. Alertas do fornecedor não substituem o bloqueio local.
4. Adaptar transporte ao fornecedor escolhido, com revisão do pacote e limite de resposta; testar com transporte simulado antes do primeiro piloto autorizado. Selecionar fornecedor não habilita automaticamente a API.
5. Validar um fluxo completo com conector de menor privilégio: recolher evidência, propor, aprovar, executar e verificar. Resposta textual não equivale a efeito confirmado.
6. Preparar instalação no servidor sempre ligado: persistência, segredos locais, serviço/reinício, backup/restauro e indisponibilidade da internet/desktop. Não copiar configurações Windows/DPAPI diretamente para Debian. Rotinas continuam sem LLM; raciocínio privado dependente do desktop aguarda.

## Papel possível do Paperclip

Instância localizada através da documentação privada do segundo cérebro, sem copiar os seus identificadores para este documento. Verificação de leitura em 01/11/2026: `/api/health` HTTP 200, `status=ok`, modo `authenticated`, exposição `private`, bootstrap `ready`; página inicial HTTP 200. Versão, adaptadores, permissões efetivas e isolamento não foram verificados. A política local já exige separação entre os espaços pessoal e empresarial; manter essa separação.

O projeto oficial descreve gestão de agentes, objetivos, tarefas e custos: https://github.com/paperclipai/paperclip . Pode servir como painel opcional de trabalho público delegado. Não substituirá nesta fase o estado canónico dos objetivos, as aprovações ou os limites financeiros do Agente Zero, evitando dois sistemas a executar/repetir o mesmo trabalho.

Antes de conectar: identificar instância e modo de hospedagem, autenticação, adaptadores, permissões, políticas de dados e tarefas automáticas. Primeiro contrato proposto: identificador opaco do pacote público, hash, estado e consumo; nenhum título privado, objetivo pessoal, nota, log interno ou credencial. Mesmo uma instalação local pode ter adaptadores externos; localidade do painel não prova privacidade. Não foram criadas tarefas ou agentes no Paperclip.

## Segurança e validação

As rotas herdam autenticação por chave e cabeçalhos privados da aplicação e aplicam limite geral de pedidos. Entradas fechadas com campos extra proibidos; erros genéricos; sem conteúdo privado em logs. Nenhum executor novo ou privilégio adicional. O bloqueio é da aplicação, não uma prova de contenção global de rede.

Testes específicos cobrem autenticação, rejeição de contexto privado/rótulos do cliente, encaminhamento sem rede/memória, modelo desativado, catálogo/hash e bloqueio global mesmo com canal legado habilitado. Testes usam banco temporário e transporte simulado; não exercitam fornecedor pago nem Paperclip real.

Validação desta etapa: suíte completa com 349 testes aprovados e sete avisos de descontinuação; após o ajuste final do estado apresentado, os 34 testes de encaminhamento/delegação passaram novamente. `git diff --check` sem erros de whitespace. Configuração local verificada sem imprimir segredos: especialista externo e delegação pública desativados. Serviços operacionais não reiniciados; as novas rotas ficam disponíveis após o próximo reinício. Nenhuma migração, publicação, commit, chamada paga ou escrita no Paperclip foi realizada.
