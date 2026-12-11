# Consolidação interna — 01/11/2026

Esta entrega reforça o agente principal local: resultados confirmados, recuperação conservadora e trabalho com limites. Não ativa worker WSL, execução de scripts, fornecedores externos nem ações administrativas remotas. As alterações Wazuh existentes no checkout foram preservadas; os testes não validam a infraestrutura Wazuh real.

## Resultados de ações

`backup.create` é a única escrita atualmente autorizável no catálogo de tarefas. `done` exige resposta `status=ok`, tamanho inteiro positivo e `integrity_verified=true`, emitido pelo handler depois de verificar a cópia SQLite com `PRAGMA quick_check`. Um retorno sem exceção não basta. `failed` e `skipped` ficam distintos; resultado incompleto ou exceção durante uma escrita tornam o efeito `uncertain`. Tarefas decididas não voltam a executar por uma segunda aprovação.

Resultados persistidos de escrita guardam apenas estado, tamanho, data e identificador do backup, sem caminho ou texto da exceção. Nomes de backup usam microssegundos para evitar colisões entre pedidos próximos. Logs de backup/arranque deixam de guardar o resultado completo ou texto de exceções.

## Agendas e revisão

- Uma ocorrência em curso bloqueia outra ocorrência da mesma agenda, mesmo se a execução ultrapassar o intervalo.
- Ao reiniciar, ocorrência interrompida passa a `uncertain` e uma agenda ativa é pausada. Um cancelamento anterior mantém-se.
- Uma escrita falhada, não realizada ou incerta pausa a recorrência. Consultas de leitura indisponíveis ficam como falha, sem serem apresentadas como sucesso.
- Uma agenda pausada com efeito incerto não pode ser retomada diretamente. O proprietário regista o que verificou e confirma a verificação; a agenda fica pausada até uma decisão separada de retomar.
- A revisão humana não prova automaticamente a recuperação: regista a declaração do proprietário. Não altera o efeito anterior para sucesso nem executa uma correção.
- Revisões têm histórico próprio na revisão 5 do banco e sobrevivem ao resultado de ocorrências futuras. O histórico é privado, não é log público ou pacote de delegação. Não é um registo criptograficamente inviolável contra um administrador do banco.
- Conclusões tardias não substituem uma reconciliação mais recente. O limite de agendas ativas também é aplicado ao retomar, com condição na atualização SQL.

API autenticada: `POST /agent-schedules/{id}/review` recebe apenas `effects_checked: true` e `note` (5–300 caracteres após aparar espaços). Requer booleano real, recusa campos extra e mantém limite de pedidos. `GET /agent-schedules/{id}/reviews` devolve as 50 revisões mais recentes. A interface mostra o formulário nas agendas incertas e bloqueia Retomar enquanto faltar revisão. Os registos anteriores continuam no banco; a limitação de 50 é de consulta.

## Capacidade do laço local

Por pedido com ferramentas: até 8 chamadas ao modelo, 3 consultas de leitura, 2 propostas, contexto serializado até 32 000 caracteres e resultado individual até 8 000 caracteres. O orçamento de tempo é de 90 segundos. Ao atingir um limite global, o agente informa que não concluiu e pede redução/divisão do âmbito, conservando as referências consultadas e propostas que ainda dependem de aprovação.

O adaptador limita os timeouts de ligação/leitura ao tempo restante e volta a avaliar o prazo antes de novas chamadas e depois da resposta. Isto não é um limite rígido de duração do processo: uma operação síncrona já iniciada não é terminada à força; ligação e leitura são timeouts separados. Caracteres são uma aproximação conservadora de contexto, não contagem exata de tokens. Não há delegação automática quando a capacidade acaba, nem envio de contexto privado a terceiros.

## Dados e ciclo dos serviços

`AGENT_ZERO_DATA_DIR` define a pasta comum de backups, logs e registo de arranque; `DATABASE_URL` continua a definir explicitamente o banco. Configurar ambos para o mesmo local operacional. A configuração desta máquina foi consolidada em pasta privada explícita fora do repositório/OneDrive, a partir de backup obtido pela própria instância ativa. As cópias históricas foram preservadas, sem fusão automática. Os caminhos e metadados particulares estão no relatório local, fora da documentação versionável.

O comando de paragem usa a mesma configuração do launcher. Valida o projeto, executável, componente e identidade dos processos antes de os parar, incluindo o processo Python filho da venv Windows. Processos desconhecidos são preservados. O arranque continua manual e em loopback; nenhum autostart foi instalado. A configuração de novas instalações também usa uma pasta explícita no perfil do proprietário.

Os testes usam banco e pasta de backups temporários. O diretório de dados também é isolado para impedir que backups sintéticos participem da retenção operacional. Esta separação é importante mesmo com banco temporário.

## Segurança e limites

As novas rotas herdam a chave API obrigatória e os cabeçalhos de privacidade do núcleo. Usam validação estrita, mensagens de erro genéricas e auditoria apenas com identificador da agenda, sem nota privada. As notas de revisão ficam locais. A migração 5 é aditiva e não altera notas/conversas existentes. O executor continua sem isolamento real e desligado. Estes controlos não provam contenção global de rede nem precisão geral em cibersegurança.

## Validação

Suíte completa: 223 testes passaram; após o ajuste final da configuração inicial, os 37 testes afetados de backup, fiabilidade, migração e interface também passaram. Os avisos restantes são de descontinuação de dependências. Os casos acrescentados cobrem resultados não confirmados, indisponibilidade, aprovação repetida, efeito incerto, concorrência entre ocorrências, conclusão tardia, cancelamento, capacidade ao retomar, revisão persistente/autenticada, validação do formulário Streamlit, contexto excessivo e resposta tardia do modelo. Backup SQLite real verificado com dados sintéticos. Não houve varredura, escrita remota ou chamada a agente externo para verificar esta entrega.
