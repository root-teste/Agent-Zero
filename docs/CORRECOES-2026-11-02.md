# Correções de segurança e regressão — 02/11/2026

Autorização: após a revisão, o proprietário pediu corrigir e reiniciar se necessário. Esta autorização permite as correções abaixo; expansão multiagente e ativação externa continuam fora desta entrega.

## Alterações

- Credenciais literais dos módulos de comunicação/homelab migradas para cofre Windows DPAPI fora do projeto/OneDrive; leitura exige chave existente e falha de forma fechada. Valores não foram mostrados nem enviados para teste nos serviços remotos. Cópias encontradas em scripts manuais e documentação também foram removidas. A verificação dos ficheiros candidatos a versionamento não encontrou os valores migrados. Isto não é auditoria completa do histórico Git/OneDrive ou de todos os segredos possíveis. Rotação/revogação externa permanece pendente; não foi realizada nem presumida.
- Corrigida a ordem de carregamento da configuração antes de resolver o caminho do cofre. A verificação usou uma execução nova, não só o processo já configurado.
- Catálogo distingue leitura passiva, operação ativa de rede, comunicação e escrita. As integrações legadas não revistas continuam visíveis como indisponíveis, sem executar o handler. Não basta ter uma função para a declarar pronta. Mantidos os handlers locais revistos e a via Wazuh existente, sem certificar novamente o RBAC remoto.
- Varreduras e notificações deixam de constar das leituras escolhíveis pelo modelo. Planos de consulta aceitam somente leituras revistas. A rota genérica não permite chamar `backup.create` diretamente; o backup continua disponível por proposta/aprovação e pela operação interna autorizada.
- Schemas limitados para texto/contexto/tópico dos handlers parametrizados. Resumo/flashcards e demais handlers não revistos não foram implementados/ativados para fazer os testes passar; devolvem indisponibilidade sem inferência ou rede. A interface desativa botões e exclui-os dos planos de consulta.
- Testes neutralizam configurações reais Wazuh/fornecedor e bloqueiam DNS, ligações de rede e subprocessos sem simulação explícita. Windows asyncio pode construir apenas o seu socketpair interno. Dois testes que usavam uma porta real supostamente fechada passaram a simular a falha de transporte. Os testes Wazuh voltam a usar as suas fontes sintéticas.
- Removida a supressão global de avisos TLS no módulo homelab. Os conectores legados continuam bloqueados até revisão de destino, TLS, credenciais, escopo e contrato.

## Evidência

Suíte completa após correções principais: **361 testes aprovados**, sete avisos de descontinuação. Após corrigir a ordem de configuração do cofre, **34 testes dirigidos** de integrações/política passaram. Interface também exercitada pelos testes AppTest da suíte; não houve inspeção visual em navegador. Falhas intermédias durante desenvolvimento foram resolvidas, não retiradas da contagem.

Backup SQLite criado e integridade confirmada antes do reinício. Verificado que não havia objetivo/job em execução antes de parar. Reinício pelos launchers existentes. API/interface/estado de orquestração HTTP 200; catálogo sem chave HTTP 401. Estado pós-reinício confirma API externa desligada e ferramentas ativas sem autorização bloqueadas no catálogo. Nenhuma migração de schema, publicação, chamada paga, varredura ou tarefa Paperclip.

## Pendências preservadas

Reativação individual dos conectores legados exige revisão e teste de cada um, incluindo evitar «available=true» quando a origem falha. O cofre guarda as credenciais existentes mas não prova validade/menor privilégio. Não foram alteradas contas ou tokens nos serviços remotos.

Continuam no backlog: propostas duráveis antes da próxima inferência, falhas tipificadas, concorrência de objetivos, tarefas/dependências por espaço, orçamento financeiro, ponte Paperclip persistente e worker isolado. Esta entrega consolida a base; não constitui implementação do orquestrador multiagente completo.
