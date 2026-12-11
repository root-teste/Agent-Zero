# Backlog de implementação preparado

01/11/2026. Todos os itens abaixo estão propostos e por implementar neste pacote. Trabalhar um incremento de cada vez. Prioridade não é autorização operacional.

## P0 — consolidar a base antes de ampliar agentes

### P0-00 — Segurança do catálogo e isolamento de testes (acrescentado em 02/11/2026)

Precede os itens seguintes. Ver [evidências atuais](REVISAO-2026-11-02.md). Preparar cópia de implementação sem credenciais; remover literais do código e planear rotação quando aplicável; classificar leitura passiva, operação ativa, escrita e comunicação; fornecer schema por ferramenta em vez de chamar todas com argumentos vazios. Bloquear rede externa/subprocessos não simulados nos testes por defeito e neutralizar configurações reais carregadas do `.env`.

Aceitação: nenhum valor secreto no código/pacote/logs; handlers e schemas compatíveis; capacidades não implementadas indisponíveis; varredura/comunicação não autorizadas como leitura passiva; testes funcionam com e sem `.env` operacional sem contactar serviços reais; quatro regressões identificadas resolvidas por correções de contrato/isolamento, não remoção de proteção. Rever a classificação de `pentest.scan` e `comm.notifications` antes de ampliar os seus corpos ou disponibilidade.

### P0-01 — Falhas tipificadas e estado de espera fiel

Inspecionar `local_model.py`, `agent_loop.py`, `routers/chat.py`, `orchestration.py` e `objectives.py`. Atualmente `ModelUnavailable` também representa resposta inválida; a espera não distingue todas as causas. O encaminhamento consultivo não é um dispatcher completo.

Aceitação: falha de transporte, JSON inválido, contexto e orçamento têm códigos limitados distintos; nenhuma exceção privada sai para cliente/logs; só a indisponibilidade de recurso apropriada produz espera. Detalhe do objetivo, resposta do chat e interface refletem o estado persistido. Preservar o contrato de erro do chat simples. Testar modelo desligado, saída inválida, timeout, ausência de contagem e retoma explícita; zero fallback externo.

### P0-02 — Proposta/checkpoint durável antes do próximo passo

Inspecionar o caminho de propostas em `agent_loop.run`: propostas são acumuladas e devolvidas ao router apenas no fim. Risco a reproduzir: modelo propõe backup e falha na chamada seguinte; a intenção pode não chegar à persistência. É hipótese concreta pelo fluxo de código, não ocorrência observada em produção.

Aceitação: proposta validada ligada ao objetivo de forma transacional antes da inferência seguinte, sem executar escrita. Falha posterior conserva proposta revisável; retoma não a duplica; limite de checkpoints não cria tarefa órfã. Testar falha após proposta, após persistência, antes da resposta HTTP, reinício e aprovação repetida.

### P0-03 — Concorrência, versão e confirmação de transições

Inspecionar claim, `event`, `finish`, fecho e cancelamento dos objetivos. Lock do chat é por processo; não é proteção global para vários workers. Evitar read-modify-write de eventos que perca atualizações.

Aceitação: posse/versão válida em cada mutação, transição falhada é sinalizada, tentativa tardia não conclui trabalho cancelado ou retomado. Testar dois workers com sessões independentes, perda de lease, reinício e cancelamento concorrente. Não reexecutar escrita para resolver incerteza. Conservar compatibilidade dos objetivos existentes.

## P1 — trabalho persistente e consumo previsível

### P1-01 — Tarefas, dependências e perfis por espaço

Criar contrato persistente a partir da especificação; preservar o mecanismo existente de jobs onde adequado em vez de duplicar filas sem necessidade. Não criar um perfil operacional por cada nome de projeto neste incremento.

Aceitação: DAG sem ciclos, dependência falhada bloqueia sucessor, IDs de outro espaço são recusados, perfis e inputs são versionados. Uma tarefa tem dono único, critério e resultado verificável. Migração aditiva ensaiada em banco sintético antigo; sem alterar produção nesta fase.

### P1-02 — Reserva do modelo e limites herdados

Aceitação: uma reserva de modelo local por vez inicialmente, fila limitada, timeout/cancelamento explícitos, ausência de starvation demonstrada por teste, orçamento herdado por subtarefas. Manter código determinístico sem passar pela fila de LLM. Não contar ausência de telemetria como consumo zero nem declarar economia de energia sem medição.

### P1-03 — Livro financeiro local, sem fornecedor real

Aceitação: reserva transacional em moeda definida por objetivo/espaço/dia/mês; concorrência não excede limite; preço versionado; reconciliação idempotente; timeout conserva reserva incerta. Testar com fornecedor fictício e relógio controlado, inclusive viragem de dia/mês e falha de persistência. API paga permanece bloqueada. Nenhum preço de modelo antigo é embutido como verdade permanente.

## P2 — coordenação Paperclip com transporte desligado

### P2-01 — Outbox/inbox, identidade e reconciliação offline

Evoluir a prévia, sem ligar ao servidor real. Definir chave opaca com identidade de instalação e idempotência suportada pelo contrato futuro. Não depender de IDs sequenciais ou só de status textual.

Aceitação: eventos duplicados/fora de ordem não criam efeitos, falha entre aceite remoto simulado e commit local fica reconciliável, pacote alterado invalida aprovação, entradas remotas nunca concluem efeitos locais. Testar cópia de banco, duas instalações, resposta malformada, destino errado e falta de autenticação. Envio real impossível por defeito.

### P2-02 — Piloto sintético de planeamento e revisão

Aceitação: uma tarefa sintética percorre dependências entre dois papéis, ambos com entregáveis e critérios; revisão consegue rejeitar uma proposta errada. Sem depender de modelos pagos, sem autoaprovação, sem acesso a notas/produção, sem publicação. Relatório distingue sucesso do mecanismo e qualidade do modelo; duas respostas concordantes não bastam como prova.

### P2-03 — Inspeção da instância e eventual adaptação real

Dependência: pedido posterior específico para inspeção/conexão. Confirmar documentação da versão instalada e contratos suportados; não reutilizar credenciais do núcleo nem ler segredos para os reproduzir no relatório. Inventário primeiro somente leitura, sem criar tarefas/agentes/companhias. Habilitar escrita ou piloto real exige escopo separado.

## P3 — expansão após evidência

- Conectores reais de menor privilégio com pré/pós-condições e reconciliação; nenhum shell administrativo genérico.
- Memória/contexto por espaço com referências e frescura; pesquisa/caches respeitam a mesma autorização.
- Especialidades por domínio conforme plano privado, em ambiente separado do pacote fornecido ao especialista externo.
- Operação no servidor sempre ligado: segredos próprios do sistema, serviço, cópias e recuperação. Sem migração automática do desktop.
- Benchmark independente com tarefas públicas/sintéticas, catálogo e resultados esperados fixados antes de ajustar prompts; medir conclusão, intervenção, latência e custo, sem prometer equivalência geral.

## Verificação mínima por incremento

1. Tests dirigidos aos comportamentos alterados, com falhas e concorrência quando pertinentes.
2. Testes de privacidade/autenticação relevantes e zero acesso de rede real nos cenários offline.
3. Compatibilidade com contratos antigos; schema novo exige migração e conservação dos dados em ambiente sintético.
4. Suíte de regressão completa após o incremento estável: `.venv/Scripts/python.exe -m pytest -q` no Windows, adaptando apenas o caminho do runtime ao ambiente.
5. `git diff --check`; resumo de riscos e limitações. Resultados são medidos pelo executor, não copiados deste documento.

Não exigir «testes passam» ocultando erros, removendo asserções de segurança ou marcando capacidades indisponíveis como concluídas.
