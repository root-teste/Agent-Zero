# Nós do lab, sessão `az chat`, memória compactada e controle de tela

Implementado em 10/11/2026. Testes: `tests/test_nodes_session.py` (45) — suíte completa 485 ✔.

## Visão
```
 az chat (.104) ── session_agent: conversa contínua, ferramentas COM argumentos, risco + aprovação
      │              modelo: local qwen3.5 (padrão) | /nuvem -> 9Router (Gemini)
      ├─ node_router.select(host): daemon online? -> fila do Node Hub (pull)
      │                            SSH com chave?  -> push (BatchMode)
      │                            senão           -> sugerir bootstrap
      ├─ knowledge: compacta a conversa ao sair (mostra o custo antes de gravar)
      └─ desktop: screenshot + visão LOCAL; mouse/teclado após /tela (mouse no canto = parar)
 Node Hub (.104:8078) <── az-node (agent/daemon.py, só stdlib) nos aparelhos
 MCP (.104:8077) expõe node.list/route/exec + memory.recall/cost ao Paperclip
```

## Risco (core/command_policy.py)
| nível | exemplos | comportamento |
|---|---|---|
| read | `df -h`, `docker ps/logs`, `systemctl status`, `qm list`, `journalctl -n`, `Get-Process` | roda direto |
| change | `systemctl restart`, `docker restart`, `apt install`, `curl`, desconhecido, `bash -c`, metacaracteres | pede aprovação (ou `/liberar`) |
| destructive | `rm`, `docker rm/prune`, `qm destroy/stop`, `systemctl stop`, `iptables -F`, `shutdown`, `find -delete` | pede SEMPRE |
| denied | vazio, string em vez de lista, NUL | não roda |
argv sempre em lista, `shell=False`; saída com segredos redigidos. O daemon tem ainda política local (`~/.az-node/policy.json`).

## Transportes
- **Daemon (pull)** — aparelho conhecido: conecta de saída no hub, token próprio (só o hash no banco), lease 90 s+timeout, resultado idempotente, lease vencido = `uncertain` (nunca reexecuta).
- **SSH (push)** — aparelho sem daemon: `ssh -o BatchMode=yes -o StrictHostKeyChecking=yes`, argv re-quotado. Usuários por host em `NODE_SSH_USERS` (.env, sem segredos).
- **Bootstrap** — copia o az-node por scp, inscreve (código de uso único via stdin), instala serviço. Sempre pede aprovação. `/rota <host>` explica as opções.

### Instalar o daemon num aparelho
No `az chat`: `/inscrever <id>` (ex.: `vm-sv1`) → mostra o comando. No aparelho:
```bash
python3 az-node.py enroll --hub http://10.20.0.104:8078 --node vm-sv1 --code azn-...
python3 az-node.py install      # systemd (root: sistema; usuário: --user + loginctl enable-linger)
```
Windows: `pythonw az-node.py run` num `.vbs` de `shell:startup` (salvar em UTF-16).

## Sessão `az chat` (`.\Iniciar-Chat.ps1` ou `python -m cli.chat`)
Comandos: `/nuvem /local /liberar /travar /tela /nos /rota <host> /inscrever <id> /memoria /compactar /ajuda /sair`.
Ferramentas do agente: inventário/rotas, `node.exec` (host `local` = este PC), `http.request` (rede própria + `NET_ALLOWED_DOMAINS`), `paperclip.agents/issues/create_issue/wake`, `brain.search`, `memory.*`, `speech.transcribe`, `pentest.scan`, `screen.describe/locate`, `input.click/move/type/hotkey/scroll/wait`, leituras do núcleo (`core.*`).
Conversa persiste em `system.db`; contexto longo vira resumo rolante (modelo local). Janela fechada à força → oferece compactar na próxima abertura.

## Memória (core/knowledge.py)
- Compactação: modelo local extrai fatos/procedimentos + 1 episódio; dedup por hash normalizado; segredos descartados.
- Custo mostrado antes de gravar. Medido em 10/11: conversa de 3.252 chars (~813 tokens) → 4 itens / 461 chars (~115 tokens), 7,1×, ~1,2 KB em disco.
- Recall: FTS5 (bm25) + importância/uso, até ~900 tokens por pergunta.
- `/memoria`: itens, disco, tokens, compressão, projeção 30/365 dias. `maintain()`: hot/warm/cold; frios sem uso → `~/.agent-zero/knowledge-archive/*.jsonl.gz` + item-resumo.

## Configuração (.env)
| chave | uso |
|---|---|
| `NODE_SSH_USERS` | `10.20.0.90=serv,10.20.0.103=root,10.20.0.109=root` |
| `NODE_HUB_PUBLIC_URL` / `NODE_HUB_HOST` / `NODE_HUB_PORT` | hub em `http://10.20.0.104:8078` |
| `NINEROUTER_API_KEY` (+ `NINEROUTER_URL`, `NINEROUTER_MODEL`) | habilita `/nuvem` — **você define** |
| `PAPERCLIP_API_KEY` (+ `PAPERCLIP_URL`, `PAPERCLIP_COMPANY_ID`) | ferramentas `paperclip.*` — **você define** |
| `NET_ALLOWED_DOMAINS` | domínios públicos liberados p/ `http.request` |

## Pendências conhecidas
- Serviço persistente do daemon e autostart do hub: criar você (o assistente não instala persistência).
- Firewall do Windows: liberar entrada TCP 8078 se algum aparelho não alcançar o hub.
- `screen.locate` depende da precisão de grounding do qwen3.5 local: conferir com `screen.describe` antes de clicar.

## Delegação Paperclip → agente local (16/11/2026)
Problema: o agente do Paperclip roda num modelo de nuvem; cada ferramenta crua que ele chama
(`node.list`, `network.inventory`, `memory.recall`…) devolve o dado bruto para a API paga.

Solução: ferramenta MCP **`agent.delegate(task, context?, issue?, private?)`** (`core/delegate.py`).
A nuvem manda só a pergunta; o Agente Zero local roda o laço da sessão com o **modelo local**
(Ollama), usa as ferramentas e devolve a conclusão curta (≤ 2.500 chars, segredos redigidos).

| regra | detalhe |
|---|---|
| sem humano | só leitura roda; mudança/destrutivo é negado e volta em `blocked` |
| fora da delegação | `input.*`, `screen.*`, `paperclip.*`, `node.bootstrap`, `memory.remember` |
| limites | 10 passos, 240 s, uma delegação por vez (uma GPU), tarefa ≤ 4.000 chars |
| `issue` | publica o resultado completo como comentário na tarefa (precisa `PAPERCLIP_API_KEY`) |
| `private=true` | a nuvem recebe só "publicado"; o conteúdo vai direto para a tarefa (LAN) |
| registro | conversa salva em `system.db` (título "Paperclip: …") e auditoria `delegate.run` |

Medido em 16/11: "aparelhos disponíveis + disco do srv-proxmox" → `node.list` + `node.exec`,
57 s, resposta de ~700 chars. O Ollama precisa estar rodando no .104 (sem ele a ferramenta
responde "modelo local indisponível" e nada é consultado).

Próximo passo possível (não feito): adaptador `http` do Paperclip chamando o Agente Zero
direto, sem modelo de nuvem. Exige `PAPERCLIP_HTTP_ADAPTER_PRIVATE_ENDPOINT_ALLOWLIST=http://10.20.0.104:<porta>`
no container do Paperclip, um endpoint que receba `{agentId, runId, context}` e a `PAPERCLIP_API_KEY`
para comentar/fechar a tarefa.

- **Ligado no Paperclip em 16/11/2026:** catálogo da conexão "az" atualizado (14 ferramentas), `agent.delegate` já entra como leitura permitida, AGENTS.md do agente reescrito para delegar tudo que toca dados do lab e não chamar as ferramentas cruas (que seguem liberadas, só por instrução). Teste PES-24: o agente chamou `agent.delegate` com `issue=PES-24`; o local rodou 1 comando de leitura no srv-proxmox e devolveu 313 chars em 9,3 s. Publicação direta na tarefa (`issue`/`private`) ainda depende de `PAPERCLIP_API_KEY` no `.env`.

- **Bloqueio e modo assíncrono (16/11/2026, noite):** no perfil "az" (ae4fd072) as entradas das ferramentas cruas foram trocadas de `include` para `exclude` (PATCH `/api/tool-profile-entries/<id>` `{effect}`; para desfazer, voltar para `include`). Na conexão "az" o agente só tem `agent.delegate`, `agent.result`, `node.exec`, `pentest.scan`. O gateway do Paperclip corta chamadas de ferramenta em 10 s (`DEFAULT_TOOL_TIMEOUT_MS`), então `agent.delegate` espera 7 s e, se não terminar, devolve `pending=true` + `job_id` para `agent.result`. Teste PES-26: `node.list` → "No such tool available"; delegação comparou discos (srv-proxmox 40%, vm-sv1 61%). O agente tende a abrir cartão "Grant access" quando esbarra em ferramenta bloqueada: responder "Not now".

- **Correções da sessão `az chat` (16/11/2026, noite):** `brain.search` nunca funcionou (consultava colunas inexistentes; o índice é FTS5 `memory(title, body, source, path, ref)`) — reescrito com MATCH + bm25. `nodes.resolve` aceita ".90"/"90"/"servidor .90". O prompt da sessão ganhou o mapa do lab (id=IP(rota)) para o modelo local não inventar IP/rede. Novas ferramentas só-leitura `files.list`, `files.read` e `memory.learn` (`core/file_tools.py`): raízes `AGENT_FILE_ROOTS` (padrão: "Projetos Code" e segundo cérebro), nega nomes com cara de segredo (secrets*, .env, *.key…), 3 arquivos por chamada em pedaços de 5 mil chars (o qwen3.5 estoura o limite de geração com textos longos e é lento: ~1 min por arquivo ou mais). Fora da delegação do Paperclip. Suíte: 495.

- **Sessão `az chat`: aprovação por sessão, saída ao vivo e fim dos laços (16/11/2026, 22h):** causa dos "limite de passos/tempo": `nmap -sV` leva ~66 s e o modelo pedia timeout de 60 s, então o comando expirava e ele repetia. Correções: programas lentos (nmap, apt, docker, find...) têm piso de 300 s; chamada idêntica repetida no mesmo pedido não roda de novo; limites subiram para 24 passos / 900 s (`AZ_MAX_STEPS`, `AZ_MAX_SECONDS`) e a espera pela aprovação não conta; ao bater o limite o modelo entrega um resumo do que achou. Aprovação: no pedido de mudança há a opção `t` (tudo nesta sessão); `/liberar tudo` libera também destrutivo; `/travar` desfaz. Visibilidade: a saída dos comandos aparece linha a linha (SSH e local, via `node_ssh.stream`), cada ferramenta mostra um resumo do que devolveu, `/detalhe` liga/desliga; impressões digitais do nmap (linhas `SF:`) são filtradas da tela e do contexto do modelo. A rota por daemon ainda não transmite ao vivo. Suíte: 501.

- **Ferramentas novas da sessão (16/11/2026, 22h30) — 80 no total:** `node.health` (uptime, discos, memória via /proc/meminfo, units com falha, containers parados, alertas), `node.audit` (portas em escuta/expostas, sshd_config, sudo, logins, falhas de login SSH por IP, atualizações de segurança), `node.logs` (journal de erros, unit ou `docker:<container>`), `lab.sweep` (saúde de todos os aparelhos com rota, em paralelo, ~8 s) — todas em `core/lab_tools.py`, com argv fixo só de leitura; `net.check`, `net.tls`, `net.dns` (`core/net_probe.py`, Python puro, só RFC1918/Tailscale); `files.search`; `memory.list` e `memory.forget` (pede aprovação). CLI: `/saude [host]` (tabela direta, sem modelo) e `/ferramentas`. As de lab e rede também valem na delegação do Paperclip; `files.*` e escrita de memória não. Achados reais em 16/11: vm-sv1 com `PermitRootLogin yes`, `PasswordAuthentication yes` e 48 atualizações de segurança pendentes; `openipmi.service` falhando no .103 e .90; `rtkit-daemon.service` na vm-sv1. Suíte: 510.

- **Revisão do modelo local — 9 melhorias aplicadas (16/11/2026, 23h):** (1) contexto 8k→32k (`OLLAMA_NUM_CTX`; medido na RTX 3060: 8k=7,6 GB, 32k=8,2 GB de VRAM, 52 tok/s em ambos); (2) decisão de ferramenta com temperature 0,2, presence_penalty 0 e **repeat_penalty 1,1** — sem o repeat_penalty a extração repetia itens até estourar o limite; (3) extração de memória sem raciocínio e com orçamento de saída próprio (`local_model.output_tokens(3500)`): trecho de 5 mil chars caiu de ~80 s (falhando) para 11 s; lote do `memory.learn` voltou a 8 arquivos; (4) `OLLAMA_KEEP_ALIVE=30m`; (5) seleção de ferramentas por assunto (`BASE_TOOLS` + `TOPIC_TOOLS`, `tools.more` mostra todas; `AZ_ROUTE_TOOLS`): prompt de 8,5 mil → ~3,5 mil chars; (6) `node.audit` traz o processo real de cada porta e o nome do container no lugar de docker-proxy; (7) régua `python -m core.agent_eval [--compare]`: 20 pedidos com dublês, histórico em `~/.agent-zero/eval-history.jsonl`; (8) chamada de ferramentas NATIVA do Ollama (`local_model.chat_tools`, `AZ_TOOL_MODE=native|json`) virou padrão — 20/20 com 42 chamadas ao modelo contra 17/20 e 67 no modo JSON em texto; os testes roteirizados rodam em json (conftest); (9) memória com origem e idade em cada item (`source_refs`: arquivo/conversa/manual), `/memoria revisar`, `/esquecer <id...>` e `/esquecer arquivo <nome>`. 138 itens antigos tiveram a origem corrigida para o arquivo. Suíte: 518. Rodar a régua antes e depois de qualquer mudança de prompt, modelo ou parâmetro.
