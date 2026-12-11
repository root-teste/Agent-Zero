# Paperclip + modelo local: exposição HTTPS e gateway

Estado (11/12/2026): **gateway do modelo implementado** (`core/model_gateway.py`, desligado até receber chave) e **autenticação do MCP endurecida**. A publicação HTTPS ainda depende das decisões no fim.

## Situação encontrada
- O MCP do Agente Zero (porta 8077) escuta em toda a LAN, em HTTP. O Paperclip chega nele direto pela LAN; o runtime do OpenCode entra sem chave por estar numa lista fixa de IPs no código.
- Os nomes HTTPS planejados (`mcp-az`, `paperclip`, `ai` no domínio próprio) ainda não resolvem na LAN: o guia `GUIA-HTTPS-NPM.md` não foi aplicado.
- O Ollama escuta só em loopback, então o Paperclip/9Router não tinha como usar o modelo local.

## As três opções para HTTPS

| | NPM interno + certificado Let's Encrypt (DNS-01) | Cloudflare Tunnel | Proxy no servidor do Paperclip |
| --- | --- | --- | --- |
| Tráfego | Fica na LAN | Passa pela Cloudflare (sai de casa) | Fica na LAN |
| Certificado | Válido em todo lugar, renovação automática | Válido, gerido pela Cloudflare | step-ca: precisa instalar a CA em cada container/cliente |
| Exposição à internet | Nenhuma porta aberta | O MCP (com ferramentas de rede) vira endereço público, protegido só por chave/Access | Nenhuma |
| Peças novas | Nenhuma: NPM e AdGuard já existem | `cloudflared` + políticas de Access | Mais um proxy para manter |
| Risco principal | DNS do container do Paperclip (resolver pelo AdGuard) | Vazamento se a política de Access falhar | Confiança na CA interna espalhada por containers |

**Recomendação: NPM interno com Let's Encrypt via desafio DNS-01 da Cloudflare** (é o que o `GUIA-HTTPS-NPM.md` já descreve). O certificado é público e válido sem distribuir a CA interna, e nada fica acessível de fora de casa. A step-ca continua útil para serviços que não têm nome público. O túnel da Cloudflare só faria sentido se o Paperclip precisasse alcançar o MCP de fora da LAN, e com ferramentas de rede isso não vale o risco.

## Desenho final
```
Paperclip ──HTTPS──> NPM ──HTTP LAN──> MCP do Agente Zero (:8077)   bearer obrigatório
Paperclip ──> 9Router ──HTTPS──> NPM ──> gateway do modelo (:8079) ──loopback──> Ollama
                      └──> API paga (só tarefas marcadas como públicas)
```

### Gateway do modelo local (`python -m core.model_gateway`, `Iniciar-Gateway.ps1`)
- `GET /v1/models` e `POST /v1/chat/completions` no formato OpenAI; `GET /health` sem dados.
- Chave própria `MODEL_GATEWAY_KEY`; sem exceção por IP. Recusa iniciar sem chave.
- Só texto: recusa `tools`, `functions`, `tool_choice`, papel `tool` e respostas com `tool_calls`.
- Só os modelos de `MODEL_GATEWAY_MODELS`; o `OLLAMA_LAB_MODEL` nunca é servido.
- Uma geração por vez (uma GPU); quem chega com ela ocupada espera até `MODEL_GATEWAY_QUEUE_WAIT` e recebe 503.
- Limites: corpo (256 KB), `max_tokens` (2048), pedidos por minuto (30), resposta (512 KB).
- Usa a API nativa do Ollama com `think=false`, porque o qwen3.5 gasta o orçamento raciocinando pela API compatível.
- Auditoria só com tamanhos, duração e contagem de tokens; nunca o conteúdo. Erros não expõem endereços internos.
- Verificado com o Ollama real: resposta em ~4 s com o modelo carregado.

### MCP
- Sem lista fixa de IPs no código: só o loopback entra sem chave. Outros hosts vão em `MCP_ALLOWED_IPS` no `.env`.
- Comparação da chave em tempo constante; chave vazia nunca é aceita.
- Pelo NPM o pedido chega com o IP do proxy, então o Paperclip precisa mandar o bearer. O IP do proxy nunca deve entrar em `MCP_ALLOWED_IPS`.

## Passos de infraestrutura (do operador)
1. AdGuard: rewrites dos três nomes para o IP do NPM; garantir que o servidor do Paperclip usa o AdGuard como DNS (ou `extra_hosts` no compose).
2. Cloudflare: token com permissão só de DNS Edit na zona.
3. NPM: proxy hosts `mcp-az` → `:8077`, `ai` → `:8079`, `paperclip` → `:3100`, todos com certificado DNS-01, Force SSL e Websockets.
4. No PC do Agente Zero: gerar `MODEL_GATEWAY_KEY`, subir o gateway com `MODEL_GATEWAY_HOST=0.0.0.0` e liberar a porta 8079 só para o IP do NPM no firewall do Windows (idem 8077).
5. 9Router: provedor apontando para `https://ai.<domínio>/v1` com a chave do gateway; regra de que nada privado vai para a API paga.
6. Paperclip: conector MCP em `https://mcp-az.<domínio>/mcp` com bearer; `pentest.scan` em "Ask first".

## Decisões pendentes
1. Confirmar a opção recomendada (NPM + Let's Encrypt DNS-01).
2. O Paperclip deve alternar entre modelo local e API paga conforme a tarefa? Qual fornecedor e modelo pago?
3. Quando o Paperclip passar a usar o HTTPS com bearer, retirar o IP dele de `MCP_ALLOWED_IPS`?
