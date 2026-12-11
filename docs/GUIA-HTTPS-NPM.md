---
title: "Guia — HTTPS via NPM + Let's Encrypt (DNS-01) para o Paperclip + MCP"
data: "2026-11-09"
---
# HTTPS na LAN para o Paperclip e o MCP do Agente Zero

**Meta:** dar HTTPS confiável (Let's Encrypt) a dois serviços, mantendo o tráfego na LAN:
- `paperclip.homelab.example` → Paperclip em `10.20.0.109:3100` (precisa de URL pública p/ assistant-connection).
- `mcp-az.homelab.example` → MCP do Agente Zero em `10.20.0.104:8077` (as "mãos" que os agentes chamam).
- (depois) `ai.homelab.example` → modelo local via 9Router `10.20.0.90:20128`.

NPM fica no **.90**. Cert via **desafio DNS-01 do Cloudflare** (não precisa abrir porta pra fora). AdGuard resolve os nomes pro IP **interno** do NPM → nada sai da LAN.

> ⚠️ **Gotcha nº 1 (DNS):** o container do Paperclip no **.109** precisa resolver `mcp-az.homelab.example` pro IP do NPM. Garanta que o **.109 usa o AdGuard (.90) como DNS**, ou adicione `extra_hosts` no docker-compose do Paperclip (`mcp-az.homelab.example:10.20.0.90`). Sem isso, o Paperclip não acha o MCP.

---

## Passo 0 — Pré-requisitos
- [ ] Acesso admin ao **NPM** (`http://10.20.0.90:81`).
- [ ] Acesso admin ao **AdGuard** (`http://10.20.0.90:3000`).
- [ ] Um **API Token do Cloudflare** com permissão **Zone → DNS → Edit** na zona `homelab.example`.
      (Cloudflare → My Profile → API Tokens → Create Token → template "Edit zone DNS" → Zone = homelab.example.)

## Passo 1 — Rewrites no AdGuard
Em **AdGuard → Filters → DNS rewrites**, adicione (apontando pro NPM, .90):
- [ ] `paperclip.homelab.example` → `10.20.0.90`
- [ ] `mcp-az.homelab.example` → `10.20.0.90`

## Passo 2 — Subir o MCP no .104 (pra o NPM ter o que proxyar)
No **desktop .104**, na pasta do Agente Zero:
```powershell
.\Iniciar-MCP.ps1
```
Ele lê o `.env` (MCP_HOST=0.0.0.0, MCP_PORT=8077, MCP_API_KEY já gerada). Deve mostrar
`MCP Agente Zero em http://0.0.0.0:8077/mcp`. Deixe rodando (depois viramos serviço).

Teste rápido na LAN (de qualquer host): `curl http://10.20.0.104:8077/mcp` deve responder (401 sem o Bearer — é o esperado).

## Passo 3 — Proxy host do MCP no NPM
NPM → **Hosts → Proxy Hosts → Add Proxy Host**:
- Aba **Details**: Domain Names = `mcp-az.homelab.example`; Scheme = **http**; Forward Hostname/IP = `10.20.0.104`; Forward Port = `8077`; ligue **Block Common Exploits** e **Websockets Support**.
- Aba **SSL**: SSL Certificate = **Request a new SSL Certificate** → marque **Use a DNS Challenge** → DNS Provider = **Cloudflare** → cole o **API Token** do Passo 0 → marque **Force SSL** e **HTTP/2** → aceite os termos → **Save**.

## Passo 4 — Proxy host do Paperclip no NPM
Repita o Passo 3 com:
- Domain = `paperclip.homelab.example`; Forward = `10.20.0.109` : `3100`; Websockets **ligado** (o Paperclip usa streaming/WS).
- SSL: mesmo fluxo DNS-01 Cloudflare, Force SSL.

## Passo 5 — Dizer ao Paperclip qual é a URL pública
No Paperclip (logado como admin da instância): **Settings → Instance** (ou equivalente) → defina a **Public URL** = `https://paperclip.homelab.example`. Isso destrava a página *Assistant Connection (MCP)*.
> Se não achar na UI, eu faço por API: `PATCH /api/instance/settings` (preciso que você confirme que é admin da instância).

## Passo 6 — Verificação
- [ ] `https://mcp-az.homelab.example/mcp` responde (401 sem Bearer) e o **cadeado é válido** (cert Let's Encrypt).
- [ ] `https://paperclip.homelab.example` abre o Paperclip com cadeado válido.
- [ ] De dentro do .109: `curl -k https://mcp-az.homelab.example/mcp` chega no MCP (testa o DNS do container — gotcha nº 1).

## Depois (comigo, dirigindo a tela)
1. Paperclip → **Connectors → Connect your own MCP server** → URL `https://mcp-az.homelab.example/mcp` → Auth = API key no header `Authorization: Bearer` → cole a **MCP_API_KEY** (está no seu `.env` do Agente Zero). Classifique as ações: `network.*`/`brain.search`/`system.snapshot` = **Allowed**; `pentest.scan` = **Ask first**.
2. Instalar a skill **home-lab-access**.
3. (WS-C) Proxy host `ai.homelab.example` → 9Router e registrar como Custom model provider (Chat Completions).

> A `MCP_API_KEY` que o Paperclip vai pedir está no arquivo `.env` do Agente Zero (linha `MCP_API_KEY=`). Copie de lá; não a exponha em chat nem commits.
