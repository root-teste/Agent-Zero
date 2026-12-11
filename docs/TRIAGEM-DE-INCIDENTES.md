# Triagem de incidentes de monitorização

Implementação local de 01/11/2026. Primeiro passo do fluxo de incidente: transformar a leitura Wazuh em evidência organizada e verificações recomendadas. A remediação, aprovação de uma alteração específica e verificação posterior ainda não estão implementadas neste fluxo.

## Utilização

- Painel Wazuh → Estado → Fazer triagem de monitorização.
- Chat Geral com ferramentas locais ativadas: o modelo pode pedir `wazuh.triage`.
- API: `GET /wazuh/triage`, com a chave API do núcleo.

A consulta usa o conector Wazuh existente e respeita a configuração de leitura. Não configura contas, não ativa SSH legado nem cria destinos de rede. Sem conector disponível devolve estado desconhecido, sem diagnóstico presumido. Não há fallback para um agente externo.

## Evidência e limites

O avaliador é determinístico. Aceita até 500 agentes, identificadores numéricos únicos, estados conhecidos e estado coerente dos componentes principais do gestor. Exige instante com fuso horário: evidência com mais de cinco minutos, ou mais de 30 segundos no futuro, é rejeitada. A data depende do relógio da máquina; não é uma assinatura da origem.

As contagens são calculadas sobre os agentes efetivamente recebidos, não copiadas da contagem global da API. A totalidade do inventário não é confirmada, incluindo possíveis limites de paginação do conector. O resultado nunca declara os sistemas saudáveis. Uma amostra sem agentes deixa a cobertura desconhecida.

Componentes principais sem execução têm prioridade alta de verificação; agentes desligados, pendentes, nunca ligados ou com estado desconhecido geram lacunas a investigar. Um agente desligado não prova computador desligado ou comprometido. Um agente ativo não prova ausência de ameaças. Alertas e vulnerabilidades não são avaliados nesta entrega.

O resultado mostra até dez ocorrências, dando prioridade ao gestor, e informa o total e o truncamento. Isto mantém a saída compatível com o orçamento do laço local. Os próximos passos são verificações textuais de leitura; não são comandos executáveis ou autorização de escrita.

## Segurança

Endpoint autenticado por chave API, com limite de pedidos e respostas sem cache. Ferramenta com catálogo fechado e sem argumentos livres; não aceita comandos, caminhos ou destinos. Erros genéricos não reproduzem exceções do conector. Validação de schema, consistência e idade é aplicada antes da interpretação.

Classificação interna e delegação externa falsa. Não são copiados nomes de hosts, IPs, credenciais, logs brutos ou nomes de agentes para o relatório; os identificadores e estados continuam a ser informação interna. Remover nomes não torna o relatório público. Não há exportação, persistência de novos incidentes, escrita no segundo cérebro pelo produto ou ação de sistema neste fluxo.

O conector continua a precisar de conta de leitura e configuração verificadas. Estes testes não provam menor privilégio na infraestrutura, contenção global de rede ou precisão geral de um agente de cibersegurança.

## Testes

Casos sintéticos sem rede verificam evidência expirada/futura, amostra vazia, identificadores duplicados/inválidos, contagens globais incorretas, estado incoerente do gestor, limite de saída, prioridade, integração no laço, autenticação, campos extra recusados, bloqueio de inclusão em pacote externo e botão da interface. Não foi executada varredura, remediação ou consulta a servidor real para validar esta entrega.

Validação final desta sessão: 250 testes passaram na suíte completa, com quatro avisos de descontinuação. Após backup consistente e atualização local, triagem autenticada HTTP 200 (estado desconhecido por falta de conector), sem chave HTTP 401 e web HTTP 200. Scripts e delegação externa permaneceram desligados.
