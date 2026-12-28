# Pesquisa na web

O agente ganha duas ferramentas quando `SEARXNG_URL` está no `.env`. Sem ela, nada muda.

| ferramenta | o que faz |
|---|---|
| `osint.search` | pesquisa um assunto e devolve título, endereço, resumo e data das páginas (`period`: `day`, `month`, `year`; `news`: só notícias) |
| `osint.verify` | pesquisa uma afirmação, lê até 4 sites diferentes e devolve os trechos que tratam dela, com o endereço |

`osint.verify` não dá veredito. O modelo compara os trechos e responde. Com um só site, o resultado avisa para não dar o
fato como confirmado. Vários sites podem repetir a mesma origem, e o programa não detecta isso.

Quando a pergunta fala em notícias ou manchetes, `osint.search` usa os buscadores de notícias, no último mês se não houver
período nem ano na consulta, e lê as 4 primeiras páginas para o modelo não depender só da manchete. Se não vier nada, tenta
sem limite de data e depois a busca comum, com aviso. Notícias sem relação com a pergunta são descartadas, e
a data vem do buscador, da página ou do endereço, quando existe. Se o modelo responder sem nenhum endereço, o agente acrescenta
no fim os endereços que a pesquisa trouxe.

## Instalar o SearXNG
Numa máquina do lab com Docker, na pasta `deploy/searxng`:

```bash
printf 'SEARXNG_SECRET=%s\nSEARXNG_HOST=IP-DA-MAQUINA\n' "$(openssl rand -hex 32)" > .env
docker compose up -d
curl "http://IP-DA-MAQUINA:8080/search?q=teste&format=json"
```

Depois, no `.env` do agente, `SEARXNG_URL=http://IP-DA-MAQUINA:8080`, e reinicie o agente. O serviço não tem senha:
deixe-o só na rede interna, nunca num túnel ou proxy público.

## Privacidade
- A consulta vai para os buscadores que o SearXNG usa, e cada página lida vê o IP da sua conexão.
- As duas ferramentas pedem a mesma liberação por sessão das outras `osint.*`. A delegação do Paperclip não as recebe.
- Consultas com segredo, IP privado, nome interno (`.local`, `.lan`…), e-mail ou CPF são recusadas antes de sair.

## Limites
- Os buscadores às vezes bloqueiam o SearXNG. O resultado lista quais falharam em `engines_failed`.
- PDF e páginas que só aparecem com JavaScript não são lidos.
- Os trechos são escolhidos por palavras em comum com a pergunta, então uma página com sinônimos pode ficar de fora.
