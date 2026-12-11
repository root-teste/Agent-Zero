# Revisão das 40 ferramentas pendentes — 02/11/2026

Atualização posterior: configuração de 13 monitores e overview implementados em [MONITORES-PRIVADOS.md](MONITORES-PRIVADOS.md). A matriz abaixo conserva o estado da primeira revisão. Estado mais recente: 33 ferramentas disponíveis; 13 monitores dependem de cadastro explícito; cinco ações de comunicação/sondagem continuam bloqueadas. Estatísticas remotas não foram implementadas como consequência de uma simples consulta HTTP.

Autorização: rever as 40 ferramentas, corrigir e ativar as seguras, preservando dados privados locais e API externa desligada. Resultado: 21 adaptadores corrigidos/autorizados; 19 permanecem bloqueados. Catálogo total: 32 autorizados, incluindo os 11 anteriores. «Autorizada» não significa que a dependência esteja instalada ou que a origem responda; o resultado informa indisponibilidade sem fabricar sucesso.

## Ferramentas corrigidas e ativadas

| Ferramenta | Contrato revisto | Verificação operacional |
| --- | --- | --- |
| network.hosts | Contagem da cache local ARP/vizinhos; não faz scan nem afirma que estão ativos | Respondeu com dados locais |
| infra.containers | Contagem de estados no Docker local; endpoint npipe/unix explícito, ignora DOCKER_HOST/contextos remotos | Recurso indisponível nesta máquina |
| infra.services | Contagem de estados dos serviços do computador local | Respondeu com dados locais |
| infra.resources | CPU, memória quando disponível e armazenamento dos dados locais | Respondeu com dados locais |
| logs.errors | Amostra de até 100 eventos/6h; apenas contagens por nível, sem mensagens brutas | Respondeu com dados locais |
| logs.recent | Amostra de até 100 eventos/6h; contagens, sem conteúdo ou comandos encontrados nos logs | Respondeu com dados locais |
| ai.models | GET de metadados ao Ollama loopback, sem modelo externo ou 9Router | Respondeu; não inicia inferência |
| ai.metrics | Medições já guardadas localmente; ausência de dados não vira zero fabricado | Respondeu |
| ai.queue | Estados dos objetivos persistentes, sem alegar fila global de GPU | Respondeu |
| security.audit | Flags da política da aplicação; não é auditoria completa de host ou rede | Respondeu |
| security.certificates | Lê apenas CA explicitamente configurada e verifica expiração; não toca chave privada ou destino remoto | Certificado/recurso indisponível à consulta |
| automation.tasks | Estados das agendas do próprio Agente Zero, sem ler comandos cron ou contas externas | Respondeu |
| automation.scripts | Metadados dos dois launchers aprovados; não lê conteúdo nem executa scripts | Respondeu |
| learn.notes | Schema query/limit; reutiliza pesquisa canónica privada e filtros de segredos | Consulta real com marcador sintético sem correspondência: disponível, zero resultados |
| learn.recommend | Pesquisa privada por contexto no índice canónico; sem SQL sobre tabelas adivinhadas | Consulta real com marcador sintético sem correspondência: disponível, zero resultados |
| learn.summarize | Entrada limitada, JSON validado e Ollama local; resultado gerado não é facto verificado | Modelo real devolveu resumo válido de texto fictício |
| learn.flashcards | Entrada/quantidade limitadas e cartões JSON validados; sem inferência externa | Modelo real devolveu dois cartões válidos de material fictício |
| pentest.report | Analisa XML Nmap fornecido, sem executar scan; rejeita DTD/entities e não devolve endereços | XML sintético processado |
| pentest.wordlists | Metadados de até 50 ficheiros/200 entradas numa pasta local fixa, sem recursão/conteúdo/symlinks/junctions | Diretório/recurso indisponível nesta máquina |
| homelab.immich | Contagem das evidências importadas em escopos ativos/autorizados; não consulta toda a fototeca | Respondeu com agregado local |
| homelab.wazuh | Reutiliza triagem pelo conector Wazuh existente, sem TLS inseguro do handler antigo | Consulta real devolveu indisponibilidade; não foi declarado sistema saudável nem alterada a configuração |

Implementação em `core/reviewed_tools.py`; o catálogo redireciona estes IDs para adaptadores revistos. Handlers legados não são reativados em bloco. Alterações de semântica foram refletidas nos títulos/limites da interface, para não apresentar disponibilidade HTTP como estatísticas ou cache ARP como inventário de hosts ativos.

## Ferramentas que permanecem bloqueadas

| Ferramenta | O que falta para ativar |
| --- | --- |
| automation.n8n | Conexão TLS explícita e conta/API de leitura limitada; não inferir zero workflows perante falha |
| comm.notifications | Canal/destinatário/conteúdo aprovados e mecanismo de envio idempotente; placeholder não envia |
| comm.messages | Separação pessoal/empresarial, escopo por conta e política de leitura de conversas |
| comm.whatsapp | Escopo por instância e credencial de menor privilégio; não consultar todas as contas |
| pentest.scan | Destino/rede, tipo de varredura, limites e aprovação específica antes de qualquer scan |
| pentest.exploit_check | Escopo e autorização de sondagens; portas/TLS remotos não são leitura puramente local |
| homelab.overview | Só agregar conectores já validados, com cobertura parcial explícita; não chamar todos os antigos |
| homelab.nextcloud | Conta restrita, TLS e API de leitura validada; conta administrativa antiga não basta |
| homelab.firefly | Token somente de leitura e finalidade definida para dados financeiros; página de login não são estatísticas |
| homelab.mealie | Endpoint/configuração e acesso limitado; distinguir página acessível de API funcional |
| homelab.grafana | Conta de leitura e destino TLS; não usar credenciais administrativas por defeito |
| homelab.prometheus | Escopo de métricas e TLS; não expor labels/endereços ou devolver valores inventados após falha |
| homelab.adguard | API de leitura/escopo DNS e credencial adequada; não tentar credenciais padrão |
| homelab.vaultwarden | Definir apenas saúde operacional; não ler conteúdo do cofre nem usar privilégio administrativo amplo |
| homelab.navidrome | Conta de leitura e autenticação correta; não testar pares de credenciais comuns |
| homelab.metube | Contrato suportado de estado; uma página HTML não confirma estatísticas de downloads |
| homelab.chatwoot | Escopo por conta/empresa e credencial limitada; sem misturar atendimento empresarial e memória pessoal |
| homelab.evolution | Escopo por instância/empresa e leitura autenticada segura, sem listar todos os contactos |
| homelab.npm | Conta de leitura/destinos explícitos; não autenticar administrador amplo para inventariar infraestrutura |

Inspeção estática identificou redirecionamentos por defeito e configuração particular nos handlers remotos antigos; a via Wazuh antiga também tinha `verify=False`, substituída no catálogo pelo conector revisto. Credenciais estarem no cofre não corrige permissões, TLS ou separação por conta. Não foram criadas contas, alteradas permissões, chamadas notificações ou feitos scans para desbloquear estes itens.

## Proteções e limites

- Rotas autenticadas e com limite de pedidos; corpos até 64 KB e campos adicionais recusados. Ferramentas parametrizadas têm formulários próprios na interface e não entram no laço automático que só sabe enviar argumentos vazios.
- Resumo/cartões partilham a exclusão de inferência do chat, prazo de 45s para novos passos/transporte e geração rápida limitada pelo adaptador local. `max_tokens` do resumo é orientação aproximada de tamanho, não contador exato do texto final. Respostas JSON inválidas ou demasiado grandes falham sem fallback. Não há garantia de correção factual da geração.
- Consultas ao Ollama aceitam apenas IP loopback, sem proxies/redirects, leitura até 64 KB e timeout. Modelos gerais continuam sujeitos à validação local existente.
- Comandos são executáveis locais fixos, sem shell, sem argumentos de comando fornecidos pelo utilizador, timeout de 5s e rejeição de saída acima de 256 KB. Esta última verificação ocorre após captura; não é contenção rígida de memória de um processo comprometido. Nenhum SSH remoto foi acrescentado.
- Resultados de logs/XML são agregados com enumerações limitadas, não mensagens brutas nem identificadores privados. Memória permanece no núcleo e não é anexada a delegações. Segredos reconhecíveis são recusados na geração, sem prometer deteção perfeita de todo segredo possível.
- API externa e integração de trabalho Paperclip continuam desligadas. Não houve nova migração de banco, publicação ou alteração de credenciais remotas.

## Validação

Suíte completa: **377 aprovados**, nove avisos de descontinuação. Após restringir valores arbitrários em logs/XML, **17 testes dirigidos** passaram. Testes incluem indisponibilidade verdadeira, schemas, bloqueio das 19 ferramentas, Docker forçado ao daemon local, JSON inválido, memória canónica, ausência de fallback, recusa de credenciais reconhecíveis, XML com DTD e interface de argumentos. Rede/subprocessos são simulados nos testes.

Backup consistente verificado antes do reinício pelos launchers. API/interface HTTP 200; catálogo sem chave HTTP 401; após atualização, catálogo reporta 32 ferramentas autorizadas e 19 bloqueadas. Consultas reais de leitura locais confirmaram recursos/serviços/logs/Ollama/agendas/metadados. Docker, CA e pasta de wordlists devolveram indisponibilidade explícita, sem instalação automática ou alegação de sucesso.
