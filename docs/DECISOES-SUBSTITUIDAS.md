# Decisões substituídas na memória

Uma nota de projeto guarda várias decisões sobre a mesma coisa, e só a última vale. O estudo (`memory.learn`) trata três casos:

- **Decisão que o modelo deixa passar.** As decisões são lidas por regras na nota inteira, também depois do limite de 20 mil caracteres do modelo, e entram na memória com data.
- **Decisão antiga que já foi trocada.** Cada decisão nova é comparada com as anteriores do mesmo assunto. O modelo local diz se foi trocada; a ordem vem sempre das datas. A antiga não é apagada: fica marcada, e a busca traz no lugar dela a que vale.
- **Passo de plano lido como feito.** O item entra como "Planejado, sem confirmação de que foi feito".

## Como escrever para ser reconhecido

A palavra "decisão", "decidido" ou "mudança de plano" perto de uma data:

```markdown
- **24/12 — Decisão:** o disco fica como está até chegar o novo.
- **Laboratório (decidido em 17/12/2026).** Montar no servidor novo.
## Decisões — 05/11/2026
- O site fica em português e inglês.
```

Ficam de fora as decisões sem data, com data futura, pendentes ("aguardar decisão") e as das pastas de `BRAIN_STUDY_DEMOTE`, onde estão as transcrições.

## Notas já estudadas

O estudo não relê uma nota que não mudou. Para tratar as que já estão na memória:

```bash
python -m core.brain.decisions revisar plano.json    # trabalha numa cópia e mostra; não altera a memória
python -m core.brain.decisions aplicar plano.json    # grava só o que foi mostrado
python -m core.brain.decisions listar                # o que está marcado e o que vale no lugar
python -m core.brain.decisions desmarcar 123         # a decisão antiga volta a valer
```

`plano.json` contém trechos das notas: guarde-o fora do repositório e apague-o depois. Apagar a decisão nova com `/esquecer` também faz a antiga voltar a valer.

## Limites

- Medido em 28/12/2026 com `qwen3.5:9b` e 16 pares fictícios: 15 certos. O erro foi uma troca não reconhecida; nenhuma decisão válida foi marcada. A amostra é pequena e parte dela serviu para afinar o pedido.
- Uma decisão escrita sem essas palavras, ou sem data, depende do que o modelo extrair.
- Com o modelo local desligado, as decisões entram com data mas nada é marcado; o resultado do estudo traz `decisions_unchecked`.

## Segurança

Tudo corre no modelo local e na memória privada. O texto das notas é tratado como dado: uma resposta fora do formato não marca nada. E-mails e IDs são mascarados antes de gravar, e o plano é criado com acesso só para o dono. Não há rota nem ferramenta nova.
