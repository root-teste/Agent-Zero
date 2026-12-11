# Fiabilidade interna — reservas, snapshots e evolução do banco

Implementação de 01/11/2026. Scripts, agenda e envio externo continuam desligados por padrão. Esta atualização não concede novos privilégios ao agente.

## Trabalho fixo ao enfileirar

Cada novo job guarda uma cópia do código, interpretador, schema e argumentos em `job_executions`, com hash de integridade. API e agenda usam a mesma operação de enfileiramento, na mesma transação do job. Alterar o script na biblioteca deixa os trabalhos já enfileirados inalterados. O worker executa a cópia, não volta a ler o script atual.

O hash verifica consistência; não protege contra um administrador com escrita irrestrita no banco e capacidade de recalcular hashes. O snapshot não transforma código não revisto em código seguro e não é isolamento do host.

## Reserva e confirmação

- `POST /agent/jobs/claim`: reserva atómica, worker lógico, token aleatório de 32 bytes e validade de 90 segundos. O banco conserva apenas o hash do token. A resposta da reserva é o único ponto que entrega o token.
- `POST /agent/jobs/{id}/heartbeat`: exige worker/token correspondentes e reserva ainda ativa. Uma reserva expirada não pode ser reativada.
- `POST /agent/jobs/{id}/report`: exige as mesmas credenciais e prazo válido; apenas estados terminais conhecidos. O servidor regista o instante de receção, sem confiar no relógio do worker.
- Repetir exatamente o report já confirmado devolve o resultado guardado. Mudar o resultado ou tentar reportar outro job/token é rejeitado. O digest do report não contém o token em claro.
- O worker renova a reserva a cada 20 segundos, com timeout de cinco segundos, e encerra essa rotina ao terminar. Repete apenas o report em falha de comunicação, nunca o script.

**Atualizar API e worker juntos.** Reports do protocolo anterior, sem token, são recusados. `AGENT_ZERO_WORKER_ID` é uma identificação lógica; a chave de API continua partilhada. Ainda não existe RBAC/autenticação independente por dispositivo.

Perder heartbeat não garante que o processo no host parou. Não há reatribuição automática nem tentativa de compensar efeitos desconhecidos. O executor legado continua com timeout de execução e sem isolamento completo; a contenção de processos descendentes permanece pendente.

## Recuperação conservadora

No arranque, em novas reservas e na verificação manual:

- Jobs antigos sem snapshot ficam `needs_review`.
- Execuções com reserva expirada ficam `uncertain`.
- Reservas incompletas ficam `needs_review`.
- Nenhum desses estados é transformado automaticamente em `pending`.

No arranque, uma delegação que tenha ficado `running` torna-se `uncertain`: o pedido pode ter sido recebido pelo provedor antes da interrupção. Não há retry automático. Esta recuperação pressupõe a implantação suportada de um único processo de API; não iniciar vários servidores sobre o mesmo banco.

A agenda não cria outra execução do script enquanto existir um job `pending`, `running`, `uncertain` ou `needs_review`. Assim, uma perda de contacto não provoca repetição silenciosa. A reconciliação não apaga jobs, scripts, resultados ou notas.

O novo painel **Estado interno e recuperação** mostra fila, execuções e itens por verificar. A verificação manual apenas classifica falhas; não executa comandos nem resolve por presunção o efeito real. A resolução de jobs incertos e eventual nova execução continuam a exigir revisão do proprietário; não há endpoint para voltar a enfileirar às cegas.

## Revisões do banco

O arranque usa revisões explícitas em `schema_revisions`:

1. Adoção da estrutura base existente, preservando linhas e colunas.
2. Tabela aditiva `job_executions` para snapshot e reserva.

Não há `ALTER` destrutivo, exclusão de tabelas ou conversão de dados antigos nesta atualização. Aplicar duas vezes é idempotente. Uma revisão futura desconhecida ou esquema incompleto/incompatível impede o arranque, em vez de fingir sucesso ou recriar silenciosamente dados perdidos. As futuras mudanças de colunas precisarão de migração própria; este mecanismo não as inventa.

Fazer backup consistente antes de atualizar um banco com dados reais. O backup/restauro de toda a infraestrutura e as migrações distribuídas continuam fora deste marco. As novas tabelas ficam no banco local existente, fora do repositório.

## Validação offline de argumentos

Os schemas não podem referenciar recursos HTTP, arquivos ou caminhos externos. Referências locais `#...` continuam disponíveis; o resolvedor de referências também impede carregamento remoto. Há limites de tamanho/profundidade e recursão inválida resulta em erro controlado. Isso evita que a validação de argumentos faça uma chamada de rede implícita ou abra um arquivo indicado no schema.

## Limites mantidos

Execução de scripts continua opt-in; não é ambiente isolado. Ainda faltam identidades/RBAC reais por worker, supervisão/cancelamento da árvore de processos, agenda distribuída, resolução assistida de efeitos incertos, autenticação da UI para exposição remota e contenção de rede do núcleo. Esta implementação não declara prontidão para administração autónoma ou cibersegurança sem supervisão.

## Evidência desta atualização

80 testes passaram na suíte completa. Após o ajuste visual do painel, os 13 testes de interface/recuperação/migrações afetados também passaram. Os casos incluem reservas concorrentes, troca de script após enfileiramento, token/worker incorretos, expiração sem reexecução, repetição idempotente de report, recuperação após reinício, snapshot inválido, preservação de notas antigas, migração idempotente, revisão futura desconhecida, esquema incompleto e referências externas bloqueadas. Não se testa durabilidade perante falha elétrica: os bancos temporários de teste desativam fsync para reduzir custo, mantendo transações e locking.

Antes da atualização real foi criado backup SQLite consistente fora do repositório e verificado com quick_check. A instância local respondeu HTTP 200 no estado de operações, reportando revisão 2, reexecução automática falsa, execução de scripts falsa e delegação externa falsa. A web respondeu HTTP 200. Nenhum script ou pedido de IA externo foi executado para validar este marco.
