# OSINT, sentinela, correções guiadas e diagnóstico

Implementado em 16/11/2026. Testes: `tests/test_osint_sentinel.py`. Suíte 555 ✔. Régua `python -m core.session.agent_eval`: 24/24 (3 rodadas).

## OSINT (`core/recon/osint.py`)
Reúne e verifica informação **pública** sobre domínios, IPs públicos, URLs e páginas. Pessoas e empresas têm guia próprio:
[OSINT de pessoas](OSINT-DE-PESSOAS.md). Alvos da rede própria são recusados (para eles: `node.audit`, `net.check`).

| ferramenta | o que traz | fonte |
|---|---|---|
| `osint.dossier` | tudo abaixo de uma vez, lista de achados, arquivo salvo com as origens | — |
| `osint.dns` | A/AAAA/MX/NS/TXT/CAA/SOA, SPF, DMARC, MTA-STS, DNSSEC, serviços usados | Cloudflare DNS-over-HTTPS |
| `osint.whois` | registro do domínio (datas, nameservers) ou dono do IP | RDAP |
| `osint.certs` | subdomínios vistos em certificados; destaca vpn/dev/admin/git… | crt.sh |
| `osint.subdomains` | subdomínios que ainda respondem e apontamentos quebrados | crt.sh + DNS |
| `osint.photo` | câmera, data, GPS, edição e incoerências de uma imagem local ou de um endereço | a própria imagem |
| `osint.exposure` | portas, software e CVEs que a internet já viu num IP | Shodan InternetDB |
| `osint.wayback` | primeira e última captura do site | Internet Archive |
| `osint.site` | redirecionamentos, servidor, cabeçalhos de segurança, título | o próprio site (1 GET) |
| `osint.fetch` | texto de uma página; `find` procura um trecho; guarda o SHA-256 | a própria página |
| `osint.wiki` | resumo de enciclopédia para conferir um fato | Wikipédia |
| `osint.cases` / `osint.case` | dossiês salvos | local |

- Cada resultado traz `source`, `url` e `fetched_at`. O dossiê fica em `<dados>/osint/<alvo>-<data>.md` (+ `.json`).
- **Liberação por sessão:** a primeira consulta pede confirmação (o alvo fica visível para as fontes). `/osint` libera;
  `/osint exemplo.com.br` já faz o dossiê. `OSINT_ALWAYS_ON=true` no `.env` dispensa a pergunta.
- Fontes sem chave. `_get` só fala com a lista `SOURCES`; `fetch`/`site` recusam endereços que resolvem para rede privada.
- A delegação do Paperclip **não** recebe `osint.*` (a nuvem não dispara consultas externas).
- `osint.photo` não identifica quem aparece na foto. Metadados podem ser editados, e redes sociais costumam apagá-los.
- Limites conhecidos: crt.sh cai com frequência (o dossiê segue e lista a fonte que falhou); `.casa`, `.local` etc. são
  recusados; a busca na web só existe com um SearXNG do lab configurado ([Pesquisa na web](PESQUISA-NA-WEB.md)).

## Sentinela (`core/sentinel.py`)
O agente acordado. Estado em `<dados>/sentinel/`.

**Esperar arquivos** — "acorde e espere o arquivo X", `/aguardar [caminho]` ou a ferramenta `watch.file`:
- caminho vazio = caixa de entrada `<dados>/inbox`; nome de arquivo que ainda não existe = espera única;
  pasta = tudo que chegar depois (o que já estava lá não dispara).
- dispara quando o tamanho fica estável entre dois ciclos de 5 s; ações: `summarize` (padrão, resumo pelo modelo
  local), `learn` (resume e guarda na memória), `notify` (só avisa com o início do arquivo).
- só pastas permitidas (`AGENT_FILE_ROOTS`) e a caixa de entrada; arquivos com cara de segredo são ignorados.
- PDF/Office ainda não são lidos (falta biblioteca): o aviso chega, sem resumo.

**Vigiar o lab** — `/vigiar lab`, `scripts/windows/Iniciar-Sentinela.ps1` ou `lab.changes` / `/mudancas` sob demanda:
- a cada `SENTINEL_LAB_MINUTES` (15) roda `node.health`; a cada 4 ciclos, `node.audit`;
- compara com a linha de base (`baseline/<host>.json`) e avisa só mudanças: serviço com falha, container parou/voltou,
  disco passou de 85%, **porta nova exposta** (crítico), **sshd_config mudou** (crítico), IP novo errando SSH,
  aparelho inalcançável (crítico). A mudança vira a nova base.
- Linha de base criada em 16/11 para srv-proxmox, srv-servidor2 e vm-sv1.

Alertas: `alerts.jsonl`, painel imediato no `az chat` (com campainha), `/alertas`, ferramenta `alerts.list`.
Só um processo vigia por vez (heartbeat); os demais acompanham.

## Correções guiadas (`node.fix`)
Passos fixos, sempre com o plano na tela e aprovação (risco destrutivo): `updates` (apt), `restart <serviço>`,
`reset-failed <serviço>`, `ssh-keys-only` (faz cópia, valida com `sshd -t` antes de recarregar). Para no primeiro
passo que falha e confere o resultado no fim. **Não foi executado em nenhum servidor real** — só testes automatizados.

## Diagnóstico e início automático
- `/diagnostico` (ou `system.diagnose`): Ollama, MCP, Node Hub, sentinela, Paperclip, 9Router, ssh, nmap, chaves,
  rotas, memória e último resultado da régua, com o que fazer em cada item parado.
- `scripts/windows/Instalar-Autostart.ps1` (você roda): cria os `.vbs` UTF-16 em `shell:startup` para Ollama, Node Hub e Sentinela;
  `-Remover` desfaz.

## Outras mudanças desta rodada
- Régua ampliada para 24 casos (OSINT e espera de arquivo).
- Cobrança por intenção: se o pedido é "lembre que…" ou "espere o arquivo…" e o modelo responde sem chamar a
  ferramenta, o laço exige a chamada uma vez (o modelo dizia "já guardei" sem guardar em ~1 de 3 tentativas).

- **Fila de aprovações no chat do Lab Hub (17/11/2026):** no modo Ferramentas do painel, leituras rodam na hora e ações que mudam algo (node.exec de mudança/destrutivo, node.fix, memory.forget, pentest.scan) viram `AgentTask` com os argumentos exatos (`arguments`, `risk`; migração rev 11; backup `~/.agent-zero/system.db.antes-rev11-*`). O cartão no painel mostra o comando e o risco; aprovar executa uma vez (`agent_tasks._approve_action`: revalida esquema e política, recusa GUI/OSINT/negado, expira em 12 h, segunda aprovação = 409) e grava o resultado como mensagem na conversa. Ferramentas do painel: `delegate.panel_tools()` = delegação + node.fix, memory.remember, memory.forget. Ponte e rotas `/agent-tasks` já existiam; `public/app.js` do Lab Hub atualizado e publicado com `deploy.sh`. Testado ponta a ponta pelo .109:3001: `touch /tmp/az-teste-aprovacao` na vm-sv1 proposto → aprovado → executado → 409 na repetição. Suíte: 545.

- **Janela ao vivo do Lab Hub — revisão (17/11/2026):** `core/routers/live.py` (criado pela sessão do dashboard) foi reforçado: (1) **Interromper mata o comando em andamento** — antes o `Stop` só era visto na próxima linha de saída e derrubava a thread que lia a saída, deixando o processo rodando até o tempo esgotar; agora `node_ssh.stream` aceita `on_line.poll` (chamado a cada 0,1 s, via `Session.cancel_check`) e mata o processo; (2) dois pedidos simultâneos na mesma conversa não passam mais juntos (reserva atômica); (3) o histórico é relido do banco a cada pedido (mensagens do painel/CLI entram no contexto); (4) `/liberar` e `/liberar tudo` voltam a travar após 2 h sem uso da conversa; (5) no máximo 32 sessões ao vivo em memória; (6) falhas são registradas no log. Em SSH, interromper encerra o cliente local; um comando remoto sem terminal pode continuar no servidor. Testes: `tests/test_live.py`. Suíte: 552.

- **Fazer você mesmo, sem abrir programas (18/11/2026):** o agente é ferramenta de pentest/manutenção que EXECUTA; não deve abrir um programa para o operador agir à mão. Caso-raiz: ao pedir "tira um print e salva em Downloads", o modelo abriu a Ferramenta de Captura em vez de capturar sozinho (não havia ferramenta para salvar o print em arquivo — `capture()` só devolvia base64 para a visão, nunca gravava). Correções: (1) nova ferramenta `screen.shot(path?, monitor?)` [change] em `core/media/desktop.py::save_shot` — tira o print por software (mss, resolução real; `monitor=0` = todos) e SALVA um PNG, padrão em Downloads (ou Desktop/Pictures/`<dados>/shots`), nunca abre app; caminho fora dessas pastas é recusado; (2) regra no prompt do sistema: NUNCA abrir programa para ação manual (captura, bloco de notas, explorer para arrastar) quando há caminho por ferramenta/comando — entregar o resultado concreto (caminho do arquivo, saída do comando); (3) roteamento por tópico reconhece "print/captura/foto da tela". `_grab()` separa a captura em resolução real da versão reduzida da visão. Testes: `tests/test_screen_shot.py`. Suíte: 557.
