# Integrações privadas e recuperação — 01/11/2026

O módulo **Integrações** reúne Conexões, Fotos e memória, Agenda, Banco de dados e Aprovações. O piloto do Immich usa um álbum escolhido na interface e no máximo 50 itens distintos desse álbum. Nenhuma credencial ou foto pessoal foi usada na validação desta implementação.

## Começar pelo Immich

1. Em **Conexões**, informe a raiz da instância privada, sem `/api`, e uma chave dedicada com `album.read` e `asset.read`. Não cole a chave no chat. Prefira uma conta com acesso apenas ao material necessário: a chave não oferece isolamento por álbum.
2. Prefira HTTPS com certificado confiável ao ambiente Python. Se a instância local só oferece HTTP, autorize explicitamente essa conexão sem criptografia. Endereços públicos, nomes DNS, redirecionamentos e proxies de ambiente não são aceitos.
3. Em **Fotos e memória**, clique em **Buscar meus álbuns**, escolha o álbum e autorize a importação. A autorização pode ser revogada nessa aba. Trocar a conexão exige autorizar novamente.
4. Clique em **Importar ou atualizar até 50 itens**. A busca consulta metadados já importados. O piloto mantém os primeiros 50 itens distintos admitidos; não percorre toda a biblioteca nem substitui os itens do piloto para importar mais fotos.
5. Selecione os itens e prepare um rascunho. Revise e proponha a escrita. Se a nota existir, carregue a versão atual e concilie o texto antes de comparar novamente.
6. Para um convite, confirme título, início, fim e fuso. Prepare um evento separado ou um fluxo conjunto de memória e agenda. Revise e aprove em **Aprovações**.

São guardados identificador, nome do arquivo, tipo, atualização da origem, captura EXIF quando disponível, fuso, cidade e país. Não são importados originais, miniaturas, rostos, embeddings, coordenadas, caminhos do servidor ou OCR. Não há nova consulta ao modelo de machine learning do Immich. Captura não comprova a data de um compromisso, a identidade de alguém ou um aniversário.

## Atualização e origem removida

A atualização compara hashes e reaproveita evidências. Se um item conhecido sair da primeira página de um álbum maior, uma consulta pelo identificador, ainda restrita ao álbum, verifica sua presença. Respostas parciais ou falhas de permissão não são tratadas como exclusões.

Quando uma atualização confirma mudança ou saída do álbum, propostas antigas precisam de revisão. Notas escritas são preservadas e deixam de ser usadas pela pesquisa de memória enquanto sua origem registrada estiver inválida. O histórico sinaliza a revisão. Revogar o álbum ou trocar a conexão invalida o escopo antigo.

Essa reconciliação ocorre quando o usuário atualiza o piloto ou aprova uma proposta com origem vinculada. Não há monitoramento contínuo ou confirmação instantânea de remoções. A leitura direta do segundo cérebro continua mostrando o arquivo preservado.

## Escrita canônica e conflitos

A proposta vincula conteúdo, caminho relativo, hash da versão anterior, pasta e evidências. Antes de aplicar, verifica novamente origem e versão. Há comparação antes/depois, backup integral da nota anterior fora do segundo cérebro, arquivo temporário com confirmação em disco e atualização incremental do índice FTS.

Uma edição manual posterior bloqueia a aprovação. Carregue a versão atual, concilie o texto e prepare outra proposta. Não há sobrescrita forçada ou fusão automática pelo modelo. Links, junctions, caminhos externos, diretórios reservados e nomes/conteúdo reconhecidos como segredos são recusados.

O controle é otimista: editores externos não compartilham a trava do agente. Existe uma janela curta entre a última comparação e a substituição de um arquivo existente. A implantação suportada usa uma instância da API. Se a nota for salva mas o índice falhar, o resultado é `applied_index_pending`; a escrita não deve ser repetida por isso.

## Agenda e fluxo conjunto

O destino é uma coleção CalDAV privada configurada com senha de aplicativo. Os horários exigem offset explícito. Não há inferência do convite pela imagem, adição de participantes, envio de convites, alteração de eventos existentes ou escolha automática de agenda.

A criação usa UID por proposta e `If-None-Match: *`; uma leitura posterior confirma o conteúdo exato. Servidores que normalizam calendários podem gerar resultado incerto mesmo após aceitar a gravação. Confira a agenda nesses casos. Repetir uma aprovação concluída não cria outro evento; falhas incertas não recebem repetição automática.

No fluxo fotos → memória → agenda, os passos compartilham evidências e aprovação. Markdown e CalDAV não compartilham transação: se a memória for salva e a agenda não for confirmada, o estado `partial` registra cada resultado. Confira a agenda antes de propor outra criação. Não há execução recorrente desse fluxo em segundo plano.

## Banco de dados e restauração

**Laboratório SQLite:** recebe cópia de até 10 MB, preserva o original e verifica integridade/chaves estrangeiras. Reparo de até 200 violações só é proposto para tabelas comuns, sem gatilhos, identificadores de linha ambíguos ou referências de entrada às tabelas afetadas. Um backup completo preserva as linhas antes da remoção; a transação verifica integridade e relações antes de confirmar. A API não aceita SQL livre ou caminhos do computador.

**Restauração em cópia:** backups do catálogo podem ser restaurados no laboratório sem substituir o banco ativo.

**Banco ativo:** prepare o plano, revise o backup e confirme a substituição na próxima inicialização. O plano dura 10 minutos. Pare e inicie pelos atalhos `Parar.ps1` e `Iniciar.ps1`. O launcher exige portas livres, hashes exatos, ausência de journal/WAL pendente e backup anterior verificado. Mudanças posteriores cancelam a substituição. Interrupção marca incerteza e bloqueia repetição. A cópia preparada é migrada/validada antes da aprovação; o banco só é substituído com os serviços parados. Iniciar diretamente o Uvicorn não aplica manutenção.

A restauração abrange o banco interno; Markdown e eventos CalDAV não são revertidos. Restaurar um banco antigo exige revisar possíveis divergências com esses dados externos. Planos, cópias preparadas e cópias anteriores ficam no diretório operacional, sem rotação automática; precisam de política de retenção própria. A migração de esquema também preserva um backup anterior fora da rotação comum de sete backups.

**PostgreSQL:** diagnóstico com conta dedicada sem privilégios administrativos, transação somente de leitura e limites de tempo. Retorna agregados, estimativas e contadores cumulativos, sem textos de consultas. Uma amostra não identifica sozinha a causa de lentidão. Nenhuma conta real foi configurada nesta etapa.

**PITR:** não há executor de recuperação PostgreSQL por instante. O painel informa `not_ready`. Faltam cópia física base validada, sequência contínua de WAL, versão compatível e ambiente isolado para recuperação/verificação. `pg_dump` não substitui esses requisitos. Nenhuma recuperação é executada em produção.

## Situação das 11 tarefas

| Caso | Implementação | Evidência e pendência |
| --- | --- | --- |
| M10 | Atualizar nota com hash, comparação e backup | Arquivos temporários; edição manual preservada |
| P07 | Escolher/autorizar álbum e pesquisar o piloto | Interface sintética; falta chave e álbum reais |
| P08 | Atualizar evidências sem duplicar e reconciliar | Mudanças, página parcial e falha testadas; falta ensaio real |
| P09 | Criar evento confirmado por CalDAV | Fluxo/proteção contra repetição testados; falta agenda e ensaio real |
| P10 | Invalidar origem e retirar memória antiga da pesquisa | Testado sem apagar nota; depende de atualização para detectar mudança remota |
| T06 | Restaurar cópia ou aprovar restauração offline | Restauração efetiva em banco sintético; banco operacional não restaurado |
| D06 | Reparar órfãos em cópia isolada | Remoção, backup e recusa de relações fora do escopo testados |
| D07 | Informar requisitos de PITR | Executor e exercício real pendentes; não concluída |
| D08 | Diagnóstico PostgreSQL de leitura | Conexão simulada; falta conta real |
| D09 | Conciliar nota manualmente e salvar com backup | Comparação, conflito, escrita e indexação testados |
| D10 | Executar memória/agenda após uma aprovação | Sucesso e resultado parcial sintéticos; falta piloto real completo |

Dez fluxos têm implementação funcional com esses limites. A suíte completa passou **305 testes**, com sete avisos de depreciação. A interface foi exercitada por AppTest, incluindo seleção de álbum; não houve inspeção visual em navegador nem uso de fotos privadas. A verificação CalDAV/PostgreSQL usa simulações, sem comprovação de compatibilidade com um servidor real.

Isso não altera automaticamente os 39/50 da avaliação anterior. A medição permanece histórica; componentes e simulações não equivalem à aprovação dos casos originais com integrações reais.

Atualização operacional verificada: API e interface HTTP 200, integração sem chave HTTP 401, banco migrado de 5 para 6 e backup anterior fixado com integridade confirmada. As três conexões ainda aguardam credenciais; não há restauração pendente. Os fluxos tipados são operados pela interface; não foi adicionado executor de argumentos livres ao chat.

## Segurança

**Autenticação:** rotas `/integrations` herdam a chave da API e limitam pedidos. Escritas usam propostas/aprovações; álbum e manutenção têm autorização explícita. Erros de validação nunca devolvem o corpo com credenciais.

**Validação:** limites de corpo/resposta, campos, UUIDs, hashes, horários, caminhos e destinos. Immich admite apenas listar álbuns e pesquisar metadados. Sem shell, SQL livre, redirecionamento ou destinos escolhidos por fotos/documentos. HTTP privado exige autorização; HTTPS verifica certificados.

**Erros:** mensagens genéricas, sem pilhas, tokens, caminhos absolutos ou endereços internos. Conteúdo e credenciais não são registrados em logs próprios da integração.

**Privacidade:** DPAPI do usuário Windows protege credenciais em `AGENT_ZERO_DATA_DIR/private`. O cofre recusa projeto/OneDrive e não oferece fallback em texto claro. Evidências, propostas e backups ficam no ambiente local. A criação aprovada envia o evento somente à agenda privada configurada. Nenhuma dessas informações entra em delegação pública. Não se declara contenção global da rede do processo.

**Isolamento:** laboratório aceita cópias identificadas pelo serviço, não executa SQL genérico nem altera produção. Restauração de produção é limitada ao launcher offline e a um backup específico. PostgreSQL não recebe executor privilegiado. A API continua com as permissões do usuário Windows.

**GitHub:** não publicar `.env`, arquivos DPAPI, bancos, evidências, identificadores/nomes de álbuns pessoais, fotos, OCR, rostos, transcrições, notas privadas, agendas, diagnósticos, logs, planos de manutenção ou backups. Exclusões são defesa adicional, não autorização para guardar esses dados no repositório.

## Referências

- [Contrato oficial Immich v3.1.0](https://raw.githubusercontent.com/immich-app/immich/v3.1.0/open-api/immich-openapi-specs.json).
- [DPAPI Windows](https://learn.microsoft.com/en-us/windows/win32/api/dpapi/nf-dpapi-cryptprotectdata).
- [CalDAV — RFC 4791](https://www.rfc-editor.org/rfc/rfc4791).
- [Psycopg 3](https://www.psycopg.org/psycopg3/docs/api/connections.html), [estatísticas PostgreSQL](https://www.postgresql.org/docs/current/monitoring-stats.html) e [requisitos de PITR](https://www.postgresql.org/docs/current/continuous-archiving.html).
