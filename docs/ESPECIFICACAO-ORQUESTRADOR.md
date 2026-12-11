# Especificação proposta do orquestrador

01/11/2026. Documento de desenho; nomes abaixo são contratos conceptuais, não tabelas/rotas já existentes. Implementar apenas sob pedido posterior.

## Arquitetura pretendida

Entrada → política determinística → objetivo → tarefas e dependências → reserva de recurso/orçamento → execução delimitada → evidência → revisão/aprovação → confirmação.

Agente Zero mantém a autoridade local; Paperclip coordena apenas trabalhos permitidos através de uma ponte. Portal de projetos, painel de coordenação e núcleo de execução são responsabilidades diferentes. Cada tarefa tem um único dono de execução; nenhum segundo scheduler pode disparar o mesmo efeito.

Um agente é um perfil versionado de função, contexto, ferramentas e limites. Não exige modelo/processo exclusivo nem memória partilhada. Reutilizar o perfil entre projetos exige execuções e contextos separados. Política começa negando acesso, inclusive entre agentes com a mesma especialidade.

## Contratos mínimos

| Entidade | Campos conceptuais mínimos |
| --- | --- |
| Objective | ID local, espaço, intenção privada, critério, versão, estado, responsável humano |
| WorkItem | ID, objetivo, espaço, perfil/versão, tipo, entradas por referência autorizada, entregável, critério, estado, orçamento, prazo da evidência |
| Dependency | Antecessor/sucessor do mesmo espaço, condição de satisfação; grafo sem ciclos |
| Attempt | ID único, tarefa/versão, proprietário da reserva, token de posse, lease, início/fim, resultado e incerteza |
| Approval | Ação/pacote exato, digest, versão, escopo, validade, aprovador, decisão |
| Evidence | Origem, instante, classificação, frescura, referência local e integridade quando aplicável |
| BudgetReservation | Escopo, moeda, preço versionado, reserva, utilização, estado de reconciliação |
| BridgeMessage | Chave opaca estável, contrato/versão, hash permitido, evento/versão, estado de entrega |

Credenciais ficam no cofre; prompts e resultados privados não são telemetria. Referência autorizada deve ser resolvida no servidor dentro do espaço permitido, não tratada como caminho arbitrário fornecido pelo modelo. Os nomes de tabelas e a revisão de migração devem ser escolhidos após inspeção do schema atual.

## Estados e posse

Estados de trabalho propostos: `planned`, `ready`, `running`, `waiting_resource`, `awaiting_approval`, `review`, `completed`, `failed`, `uncertain`, `cancelled`.

- `planned → ready`: entradas e dependências verificadas. Uma dependência falhada bloqueia, não desaparece.
- `ready → running`: claim atómico e reserva de recursos; um token identifica o único attempt autorizado a escrever resultados.
- `running → waiting_resource`: somente quando há certeza de que nenhum efeito ficou pendente. Timeout após possível efeito vai para `uncertain`.
- `running → review`: há entregável/evidência; ainda não é conclusão.
- `review → completed`: critério verificado por regra/teste ou decisão humana explícita, com limites claros sobre o que foi observado.
- `running → uncertain`: perda de posse, queda ou efeito não confirmado; parar novas ações e reconciliar.
- Cancelamento invalida a versão de posse; trabalho já enviado pode continuar externamente e precisa de reconciliação. Cancelar objetivo não presume cancelamento de tarefas/agendas anteriores.

Leituras com validade vencida devem ser renovadas quando necessárias à decisão. Não reutilizar checkpoints como prova de estado atual. Tentativa antiga não altera estado de uma tentativa nova ou cancelada. Reinício converte execução interrompida de forma conservadora, sem retoma automática.

## Falhas e propostas duráveis

Separar indisponibilidade de transporte, resposta inválida, contexto excedido, geração cortada, orçamento esgotado, ferramenta indisponível e perda de posse. Uma exceção genérica de modelo não deve provocar sempre «aguarda modelo local».

Registar uma proposta validada e a ligação ao objetivo antes de pedir ao modelo o passo seguinte. Se a inferência seguinte falhar, a proposta deve continuar visível e dependente de aprovação. Persistir sem executar a escrita. Checkpoint e criação da proposta precisam de uma fronteira transacional que não deixe uma tarefa órfã. Operações de leitura não devem ser repetidas automaticamente para reconstruir o que já foi recolhido.

## Economia e recursos locais

Primeiro usar ferramentas determinísticas do catálogo para operações conhecidas. Não criar roteador de texto livre que adivinhe ações privilegiadas por palavras-chave. Um plano gerado deve ser validado contra capacidades efetivas.

Começar com uma fila de inferência local e uma reserva de modelo por vez; priorizar pedidos interativos sem starvation de tarefas agendadas. Medir antes de aumentar concorrência. Não carregar um modelo por agente. Disponibilidade configurada, saúde observada e recurso reservado são estados diferentes.

Cache só para resultados permitidos dentro do mesmo espaço, com chave versionada por ferramenta/argumentos/perfil e validade da evidência. Segredos e respostas privadas não podem ir para cache externo. Uma cache não pode evitar autorização nem renovar a idade da evidência.

## Orçamento financeiro antes de transporte pago

Preços explícitos/versionados e aritmética exata em unidades monetárias inteiras ou Decimal. Reservar o máximo faturável previsto antes da chamada, incluindo raciocínio quando faturável. Se o limite não puder ser determinado, não enviar. Tetos por objetivo, espaço, dia e mês com janelas e moeda definidas.

Reserva e claim devem impedir que duas chamadas simultâneas ultrapassem o saldo. Após timeout incerto, conservar a reserva até reconciliação; ausência de contagem não significa zero. Preço desconhecido/expirado bloqueia. Usar telemetria do fornecedor para reconciliar, nunca como única barreira de gasto. Novas subtarefas herdam o orçamento restante e não o reiniciam.

## Ponte Paperclip

Na primeira fase: `preview` offline → outbox local → transporte desativado. Antes de qualquer envio real: verificar versão, API suportada, autenticação, conta/espaço, adaptadores, permissões, política de dados e efeitos de notificações/rotinas. Não inventar endpoints com base na prévia existente.

Só aceitar pacotes públicos/sintéticos reconstruídos do catálogo. Hash correspondente e aprovação exata são verificados no envio, não apenas na criação. Alteração do pacote invalida aprovação. Entrada remota não pode alterar ferramentas, aprovações, classificação ou credenciais.

Mapear IDs locais/remotos e manter outbox/inbox persistentes com chaves de evento únicas. Repetição de evento não cria outra tarefa; eventos antigos ou fora de ordem não regridem estado. Falha depois de aceite remoto mas antes da confirmação local exige consultar pela chave idempotente ou marcar incerto. Não prometer exactly-once numa API que não suporta reconciliação. A chave UUID derivada da prévia atual não prova unicidade entre instalações/cópias do banco; o contrato futuro deve definir identidade da instalação, evitar exposição de IDs sequenciais e testar colisões/duplicação.

Agente Zero confirma efeitos locais. Paperclip pode apresentar trabalho e resposta, mas `completed` remoto significa apenas entregável recebido até a verificação local. Budget e aprovações locais não são substituídos pelos do painel.

## Especialidades e expansão

Perfis genéricos candidatos: planeamento, investigação pública, desenvolvimento isolado, revisão/testes, edição e operações de leitura. Perfis privados de memória permanecem locais. Perfis empresariais recebem apenas fontes autorizadas da empresa; não têm acesso ao segundo cérebro.

Primeiro piloto: tarefa sintética, dois papéis (planeador e revisor), sem chamadas pagas, sem acesso administrativo e sem publicação. Aceitar especialista novo apenas com entregável verificável, dados autorizados, orçamento, política de erro e teste de isolamento. Não implementar automaticamente todos os perfis nem uma hierarquia de gestores.

## Migração e operação

Migrações aditivas e ensaiadas numa cópia sintética; validar versão, contagens e invariantes. Backup consistente e restauro verificado são requisitos distintos. Não experimentar falhas na produção pessoal. Dados operacionais ficam fora do repositório/OneDrive; documentação e configuração de exemplo não contêm caminhos privados, chaves ou URLs internos.

Portabilidade para Debian exige desenho próprio para segredos (DPAPI Windows não é portável), serviço, permissões, armazenamento, GPU remota e falhas de ligação. Sem mover dados ou ativar serviço como efeito colateral do desenvolvimento.
