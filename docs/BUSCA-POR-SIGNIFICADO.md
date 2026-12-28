# Busca por significado na memória

Sem ela, a memória só encontra itens que tenham as mesmas palavras da pergunta. Com ela, "existe cópia de segurança?" também encontra "o backup roda às 3h". As duas buscas correm juntas e um item encontrado por ambas sobe na lista.

Vale para o contexto que o agente recebe a cada pedido, para `memory.recall` e para o servidor MCP. Vem desligada.

## Ligar

1. Baixe o modelo de vetores, multilíngue: `ollama pull bge-m3`.
2. No serviço do Ollama, use `OLLAMA_MAX_LOADED_MODELS=2` e reinicie-o. **Com o valor 1, cada pergunta descarrega o modelo de conversa e o recarrega em seguida, o que deixa tudo lento.**
3. No `.env`: `AGENT_ZERO_ENABLE_SEMANTIC_MEMORY=true`.
4. Crie o índice: `python -m core.brain.semantic index`. Pode interromper; ele continua de onde parou.
5. Reinicie a API, o chat e o MCP.

Itens novos são indexados em segundo plano, até 256 por minuto, quando a memória é consultada. Até lá são encontrados por palavras.

## Conferir

```bash
python -m core.brain.semantic status
python -m core.brain.semantic compare "existe cópia de segurança?"   # antes x depois, sem alterar nada
```

Se vierem itens sem relação, suba `SEMANTIC_MIN_SCORE`; se faltarem, baixe. O valor certo depende do modelo. Trocar `OLLAMA_EMBED_MODEL` exige indexar de novo.

## Medição

Em 26/12/2026, com `bge-m3` no processador, limite 0,5, 56 fatos fictícios em português (alguns escritos para confundir, como "capital de giro") e 8 resultados por pergunta:

| | Só palavras, antes | Primeira versão | Com filtro de assunto |
|---|---|---|---|
| Fato certo entre os 8, em 36 perguntas | 6 | 28 | 28 |
| Nomes exatos (máquina, porta, serviço), em 8 | 8 | 8 | 8 |
| Itens trazidos por 24 perguntas sem relação | 29 | 38 | 15 |

É uma amostra pequena e escrita junto com o código; confira com `compare` na sua memória. O `qwen3-embedding:0.6b` ocupa metade do disco, mas acertou menos.

## Como funciona

- Os vetores são gerados pelo Ollama em loopback, no processador por padrão (`OLLAMA_EMBED_CPU=true`), e nada sai da máquina.
- O índice fica em `<dados>/knowledge-vectors.db`, com permissão 600. Não guarda o texto, mas é dado privado: vetores permitem inferir parte do conteúdo.
- O índice é separado do `system.db`: não há migração, não entra no backup, e pode ser apagado e recriado.
- Um vetor só vale para o texto exato que o gerou. Itens editados ou apagados nunca voltam por um vetor antigo.
- Se o modelo falhar, a busca responde só por palavras e tenta de novo após 60 segundos.
- As listas são combinadas pela posição de cada item (reciprocal rank fusion); a importância serve de desempate.
- Palavras de ligação e de pergunta ("como", "está", "para") não contam na busca por palavras, com ou sem vetores.
- Um item achado só por palavra precisa de semelhança mínima de `SEMANTIC_MIN_SCORE` menos 0,1. Ficam isentos os itens ainda sem vetor e os que contêm um nome pedido: termo com dígito, como `hp7550`, ou nome próprio, como Grafana. Nome próprio é a palavra que, no meio das frases da memória, aparece com maiúscula em pelo menos 80% das vezes, ou que só aparece em início de frase; a pergunta pode vir em minúsculas.
