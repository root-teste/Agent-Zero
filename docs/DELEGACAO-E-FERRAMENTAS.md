# Ferramentas de leitura e delegação pública — segundo marco

## O que está implementado

Três ferramentas locais versionadas, sem shell nem argumentos livres: `system.snapshot`, `storage.snapshot` e `memory.status`. Consultam sistema operativo/arquitetura/CPU, espaço no disco dos dados da aplicação e metadados do índice de memória. Não expõem nomes de utilizadores, IPs, caminhos ou conteúdo das notas. Resultados continuam classificados como internos e não são aceites no canal de delegação.

`POST /tools/plan` prepara no máximo três consultas. Uma capacidade desconhecida devolve `needs_capability` com zero passos; o sistema não improvisa comandos nem envia contexto a outro modelo. A preparação de plano não executa ações. Cada ferramenta pode ser consultada na interface web.

O canal de delegação aceita três tipos públicos revistos: desenho de fila, contrato de conector de leitura e estrutura de relatório de segurança. O pedido contém apenas tipo e idioma enumerados. O servidor constrói o objetivo genérico e referências oficiais a partir do catálogo no código. Não lê chat, notas, arquivos ou resultados de ferramentas para construir esse pacote. Não existe campo de prompt livre, anexo, classificação declarada pelo cliente ou URL fornecida na chamada.

Esta restrição é intencional: um resumo ou pseudonimização de uma nota privada não é considerado público. A classificação `public` não é uma prova fornecida pelo utilizador ou pelo LLM; deriva da reconstrução do pacote exato a partir do catálogo revisto. Novos tipos exigem revisão do código e testes.

## Fluxo

1. Preparar na interface um pacote do catálogo, sem chamada de IA.
2. Rever o pacote completo e aprovar o respetivo hash.
3. Se o envio estiver configurado, enviar o pacote aprovado uma única vez.
4. Guardar a resposta como não confiável, sem executar código, ferramentas ou instruções.

Estados persistidos numa tabela nova: `prepared → approved → running → completed/uncertain`. A reserva de envio é atómica. Repetir um pedido concluído devolve o resultado guardado. Timeout, resposta inválida ou falha de rede tornam o resultado incerto e não permitem repetição automática: o provedor pode já ter recebido o pedido. Uma aprovação não pode voltar a abrir uma tarefa iniciada.

O hash, sozinho, não basta. Antes de aprovar e enviar, o servidor reconstrói o pacote a partir do catálogo atual e compara todo o conteúdo. Alterações no banco, mesmo acompanhadas por novo hash, não tornam um objetivo privado delegável. Mudanças do catálogo invalidam pacotes antigos incompatíveis.

## Configuração e limites

O envio permanece desligado por padrão, sem endpoint/modelo/chave reais configurados por esta implementação:

```dotenv
AGENT_ZERO_ENABLE_PUBLIC_DELEGATION=false
PUBLIC_AGENT_URL=
PUBLIC_AGENT_MODEL=
PUBLIC_AGENT_KEY=
```

Quando explicitamente configurado, o adaptador usa um endpoint compatível com `/v1/chat/completions`, por HTTPS ou HTTP num IP de loopback. Sem proxies herdados do ambiente, redirects, fallback, retries ou subdelegação. O pedido impõe uma chamada e 1200 tokens de saída; a leitura tem timeouts e limite de 128 KB. O provedor pode aplicar limites próprios. Uma configuração local pode encaminhar para nuvem; a privacidade depende do conteúdo público do pacote, não do endereço do gateway.

Não foi configurado nem contactado um agente externo real neste marco. O transporte é verificado com respostas simuladas. A resposta externa pode conter erros ou instruções maliciosas: é apenas texto não confiável, mostrado como texto, sem acesso às ferramentas. Chaves ficam no servidor, fora do pacote.

## Integração com o chat

Chat privado, ferramentas locais e delegação são painéis separados nesta versão. O modelo de conversa não escolhe ferramentas, aprova pacotes ou envia automaticamente tarefas. Essa ligação deverá usar a mesma validação, sem permitir ao modelo construir prompts externos com o contexto privado. O planeador atual é determinístico e limitado; não se declara um planeador autónomo geral nem avaliação universal de capacidade.

O núcleo continua sem contenção de rede pelo sistema operativo e com a autenticação local partilhada existente. Não se declara proteção global para todos os caminhos do processo: este marco restringe o novo canal de delegação. O adaptador de inferência privada e outras integrações precisam das suas próprias verificações.

## Dados e atualização

Nova tabela `public_delegations`, sem alteração ou exclusão de tabelas/colunas anteriores. Criada no lifespan existente. A aplicação ainda precisa de migrações versionadas para futuras alterações de esquema. Resultados e registos ficam no banco local de dados, nunca no repositório. Ao implementar retenção, incluir também estes registos e backups.

## Fontes públicas do catálogo

- [Python sqlite3](https://docs.python.org/3/library/sqlite3.html) — referência para o problema genérico de persistência/transações.
- [Wazuh RBAC](https://documentation.wazuh.com/current/user-manual/api/rbac/index.html) — referência para permissões em conectores.
- [Nmap XML](https://nmap.org/book/output-formats-xml-output.html) — referência para um formato de relatório com evidências.

As URLs foram consultadas em 01/11/2026. O código não descarrega o conteúdo destas páginas nem executa exemplos.

## Verificação deste marco

Em 01/11/2026 passaram 62 testes da suíte e, separadamente, o novo teste de interface de operações (63 casos distintos no total). Cobertura inclui rejeição de campos privados, alterações de pacote com hash recalculado, aprovação, concorrência, envio único, resposta incerta, limites de saída, redirects, tool calls externos e ferramentas sem shell/rede. Os testes usam dados sintéticos; o transporte externo foi simulado.

Na instância local foram verificados HTTP 200 em health/catálogos/consulta de sistema e HTTP 422 ao tentar anexar texto livre ao pedido público. O envio externo está desligado, sem destino configurado por esta implementação. Antes do arranque foi criado backup consistente do banco fora do repositório. O prazo de arranque foi aumentado para acomodar a inicialização no Windows sob carga, após uma tentativa exceder o prazo anterior.

Há também alterações de chat/perfis feitas em paralelo no mesmo checkout; foram preservadas. Esta entrega não publica nem atribui essas alterações a este marco.
