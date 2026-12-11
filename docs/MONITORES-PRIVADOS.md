# Monitores privados — implementação 02/11/2026

Pedido: implementar o necessário após a revisão das ferramentas. Esta entrega acrescenta configuração segura para consultas de disponibilidade dos serviços pendentes, sem ativar APIs externas de IA, estatísticas privadas, notificações ou varreduras.

## O que está implementado

- Perfis para n8n, Nextcloud, Firefly, Mealie, Grafana, Prometheus, AdGuard, Vaultwarden, Navidrome, MeTube, Chatwoot, Evolution e Nginx Proxy Manager.
- Configuração em Integrações → Conexões → Disponibilidade de serviços privados: serviço, origem privada sem caminho, CA pública opcional e autorização. HTTP só pode ser guardado com opção explícita; não há credenciais neste contrato.
- Persistência cifrada DPAPI em `service_monitors`, fora do repositório/OneDrive; atualização atómica, revogação e recusa de substituir cofre corrompido. Sem alteração de schema.
- Rotas autenticadas `GET/POST /integrations/service-monitors` e `POST /integrations/service-monitors/revoke`, com limite de corpo, campos fechados e consentimento booleano estrito. Guardar ou revogar não contacta o serviço.
- Cada ferramenta remota só fica disponível quando o seu perfil existe. O catálogo usa o novo adaptador e nunca o handler legado com credenciais administrativas. Apenas GET da raiz, cabeçalhos; não segue redirects, não lê corpo, não usa proxies/netrc, não envia autenticação e não recebe prompts/notas.
- Destinos: apenas origens IP privadas/loopback, sem DNS, userinfo, query, fragmento ou caminho arbitrário. TLS verificado por sistema ou CA pública local validada; nunca `verify=False`. Limites de ligação/leitura: 2/3 segundos. Não é garantia de timeout rígido total do processo.
- `homelab.overview` mostra configuração/cobertura parcial local, sem chamar todos os serviços automaticamente. Pode haver serviço acessível sem saúde confirmada. Um HTTP 401 é autenticação exigida, não ausência do serviço; HTTP 503 é erro HTTP, não sucesso operacional.

## O que não foi transformado em estatística

Estes monitores confirmam apenas resposta HTTP da origem indicada. Não contam workflows, transações financeiras, contactos, passwords, downloads ou métricas de clientes. Títulos e respostas indicam esse escopo reduzido (`statistics_available=false`, `health_confirmed=false`). A API real de cada serviço precisa de contrato, conta limitada e autorização próprios para obter esses dados no futuro.

O cadastro aceita origem/CA fornecidas pelo proprietário. Não foram adivinhadas URLs, reutilizadas credenciais antigas, criadas contas remotas ou aprovadas automaticamente exceções de HTTP. Na ausência de perfil, a ferramenta continua indisponível. Revogar impede novas consultas; não pode desfazer uma ligação já em curso.

## Diagnóstico Wazuh e CA

A CA configurada existe e é um certificado público analisável. A ferramenta de expiração foi corrigida para tratar o PEM como bytes antes da análise, evitando rejeitar conteúdo legítimo por caracteres fora de ASCII. Isto não demonstra que seja a CA correta da API.

Na consulta diagnóstica com TLS ativo, a API Wazuh falhou por cadeia de confiança/issuer antes de autenticar. O erro deixou de ser apresentado como simples falha de autenticação: agora distingue certificado TLS, conexão e demais erros de autenticação. Não foram modificadas credenciais, desativada validação TLS, fixado certificado obtido por ligação insegura nem retomado SSH administrativo.

Para recuperar a consulta real é necessário fornecer a CA que assina o certificado da API por uma fonte confiável, e depois validar RBAC/resultado. Ter um ficheiro CA válido não significa que ele assine esse servidor. Docker local e diretório de wordlists continuam dependências ausentes; não foi instalado software pesado nem criado acervo vazio para fabricar disponibilidade.

## Segurança e validação

Sem conteúdo privado ou credenciais no transporte destes monitores e sem resposta bruta nos resultados. Endereços/caminhos não são devolvidos pelo estado público da API autenticada. Perfis são locais, não sincronizados para Paperclip ou especialista externo. Resultados dos monitores continuam classificados internos e proibidos no pacote de delegação.

Testes incluem origem pública/hostname recusados, HTTP sem autorização, booleanos não estritos, corpo privado extra, configuração sem rede, revogação, cofre corrompido, chave privada no lugar de CA, redirects, 401/503, falha TLS sem downgrade, ausência de leitura de corpo/credenciais e interface. Rede e cofre são simulados nos testes. O sucesso de testes não verifica saúde dos serviços remotos.

Resultado: suíte completa com **396 aprovados**, dez avisos de descontinuação. Após acrescentar regressão para CA PEM com comentário UTF-8, **20 testes dirigidos** passaram. Backup consistente verificado e serviços reiniciados pelos launchers. Após reinício: API/interface HTTP 200, monitor sem chave HTTP 401, certificado CA local disponível e overview local disponível. Catálogo: **33 disponíveis; 13 monitores implementados por configurar; cinco ferramentas de comunicação/sondagem continuam bloqueadas**. Nenhum perfil remoto foi cadastrado automaticamente (zero configurados); endereços e CAs precisam ser selecionados na interface pelo proprietário. Sem chamadas de estatísticas, instalação de Docker ou alteração de confiança TLS.
