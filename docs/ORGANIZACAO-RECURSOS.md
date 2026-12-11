# Organização de 30-Recursos — diagnóstico e plano

Data: 01/11/2026. Só leitura: nenhum ficheiro do segundo cérebro foi movido, renomeado ou editado.

## Diagnóstico (contagem real)

| Subpasta | Notas .md | Conteúdo |
| --- | --- | --- |
| ChatGPT-Antigo/Conversas | 490 | Exportação de conversas, com `created` no frontmatter |
| ChatGPT-Antigo/Originais | 0 .md | 5 .json e 1 .zip (originais, não indexados como notas) |
| Gemini-Antigo/Conversas | 741 | Histórico após deduplicação |
| Gemini-Antigo/Originais | 0 .md | PDFs, áudios, imagens, vídeos e um HTML |
| NotebookLM/Textos | 100 | Textos extraídos de fontes |
| NotebookLM/Cadernos | 13 | Cadernos |
| NotebookLM/Originais | 0 .md | HTML, JSON, áudio e imagens |
| Google-Atividade/Originais | 0 .md | 3 HTML |

Total: 1345 notas em `30-Recursos`, das quais 1231 são conversas importadas (ChatGPT e Gemini). A leitura do painel cobre 1439 notas no total, abaixo do limite de 5000 ficheiros; não há truncagem.

## Porque não mover os ficheiros

- `90-Config/Memoria-e-Captura.md` e `AGENTS.md` pedem preservar exportações, snapshots e históricos, e não editar arquivos de origem.
- Mover ficheiros quebra wikilinks e os caminhos guardados no índice `memoria.sqlite`, que só é reconstruído com `Memoria.ps1 reindexar`.
- O painel já oferece a visão organizada sem alterar nada.

## O que o painel faz agora

- **Segundo cérebro → Organização:** árvore área → pasta → ano, com botão "Explorar" que filtra a lista por pasta.
- **Segundo cérebro → Explorar:** filtro de pasta com botão para limpar.
- **Rede:** o mapa mostra as 250 notas mais ligadas (limite ajustável até 600) para manter a simulação fluida; a legenda explica o limite.
- **Avisos:** se a leitura atingir o limite de ficheiros, o painel mostra um aviso.

## Plano sugerido (aguarda aprovação)

1. Criar uma nota-índice por fonte (ChatGPT, Gemini, NotebookLM) com links para os anos, sem mover originais. Isto é uma escrita no segundo cérebro: exige aprovação e execução de `Auditar-Conexoes.ps1` e reindexação depois.
2. Verificar duplicados no Gemini antes de qualquer remoção de cópias. Nada é apagado sem prova e backup.
3. Só depois avaliar movimentações, com lista prévia, backup e reindexação.
