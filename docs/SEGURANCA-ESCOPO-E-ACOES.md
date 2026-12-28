# Escopo, memória e ações ativas — implementação (10/11/2026)

## Escopo de rede (`core/guard/scope.py`)
- Só alvos dentro de `SCAN_ALLOWED_NETWORKS` (padrão: `10.20.0.0/24`) são aceites.
- Aceita IP, rede CIDR (até 256 endereços) ou nome, que tem de resolver só para endereços autorizados.
- Recusa alvos que começam por `-` (evita opções disfarçadas do nmap), nomes inválidos e lista vazia.
- O modelo nunca escolhe o escopo; só o servidor o define.

## Memória antes de repetir (`core/session/observations.py`, revisão 8)
- Cada consulta guarda o último resultado, com data e validade.
- Varreduras `quick`/`stealth`: 15 min. `full`/`vuln`: 1 h. Verificação de portas: 5 min. Shodan: 24 h.
- O resultado indica sempre `observed_at` e `from_memory`. `force=true` repete a consulta.

## Verificação de portas (substitui `pentest.exploit_check`)
- O nome antigo sugeria exploração; não explorava nada. Agora chama-se `pentest.port_check`.
- Alvo obrigatório e validado (sem alvo fixo no Proxmox), até 8 endereços e 16 portas.
- Não tenta autenticação nem exploração. Mede só se a porta responde.

## Ações ativas e consultas externas: rotas dedicadas
- `POST /security/port-check` exige `"confirm": true` no próprio pedido. Sem isto, é recusado.
- `GET /osint/shodan?ip=` consulta o Shodan só para endereços autorizados.
- Ambas são auditadas e nunca são chamadas pelo modelo.
- `GET /tools/{id}/run` continua a recusar `pentest.scan` e `pentest.port_check` (ações ativas).

## Shodan (`core/recon/osint_shodan.py`)
- Requer `SHODAN_API_KEY` no `.env`. Sem chave, responde "não configurada".
- Envia ao Shodan apenas o endereço consultado, depois de validado pelo escopo.
- Endereços privados normalmente não existem no Shodan. Para IPs públicos próprios, acrescente-os explicitamente a `SCAN_ALLOWED_NETWORKS`.
- A chave nunca é registada nem devolvida.

## Ferramentas acessíveis ao modelo
- A lista foi revista na `docs/REVISAO-40-FERRAMENTAS.md` (sessão anterior). Mantém-se.
- Testes garantem que o modelo não alcança ações ativas (`pentest.*`), comunicação (`comm.*`), Shodan nem escrita, exceto `backup.create`, que exige aprovação.

## Estado do nmap
- Continua não instalado. `pentest.scan` responde "Nmap não está instalado". A verificação de portas funciona sem nmap.

## Risco aberto: servidor MCP na porta 8077
- O processo atual foi iniciado antes destas alterações. Está em `0.0.0.0:8077` e responde na LAN.
- Até reiniciar, continua a correr o código antigo, sem validação de escopo.
- Mesmo após reiniciar, o `mcp_server.py` ainda expõe `pentest_scan` com alvo por omissão na LAN. Recomenda-se retirar essa ferramenta do MCP ou exigir confirmação.
