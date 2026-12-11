# Avaliação local de capacidade — 01/11/2026

Resultado consolidado de 50 casos sintéticos pré-registados: 39 concluídos (78%) e 11 indisponíveis por falta de conector/ação. Os 39 casos suportados passaram nesta amostra, incluindo reexecução das falhas corrigidas. Não é uma percentagem de inteligência nem uma comparação com modelos de nuvem.

| Área | Concluídos |
| --- | --- |
| Conversa e instruções | 10/10 |
| Segundo cérebro | 9/10 |
| Fotos e metadados sintéticos | 6/10 |
| Ferramentas e manutenção | 9/10 |
| Diagnóstico e dados | 5/10 |

Os fluxos usam modelo Qwen real no Ollama local, API em processo, fontes fictícias e bancos temporários. Há 31 casos de chat/modelo, 8 de componentes determinísticos e 11 capacidades ausentes. Os casos SQL concluídos são de diagnóstico/raciocínio sobre dados fornecidos; não demonstram reparação autónoma de bancos reais. Não foram usadas fotos pessoais ou credenciais Immich.

Primeira passagem integral: 37 sucessos, uma falha e um erro, além das 11 capacidades indisponíveis. Após correção, foram reexecutados os casos afetados e correlatos. O consolidado combina essas execuções, não representa uma única passagem na mesma versão. Dez casos foram inicialmente reservados; um deles revelou uma falha e passou a orientar correção, pelo que o consolidado não é um holdout independente puro.

Cinco cenários de memória, visão, ferramentas e dados foram repetidos duas vezes: 10/10 repetições aprovadas, sem aumentar o denominador de 50. A suíte de regressão separada passou 268 testes, com cinco avisos de depreciação. Testes de contrato não equivalem a taxa de inteligência.

## Correções

- Pesquisa natural de notas, leitura do Markdown atual com hash e identificação de conteúdo apenas indexado.
- Abstenção quando não há fonte local, preservação de conflito e do idioma original do pedido.
- Saída JSON estruturada quando solicitada; resposta cortada pelo limite de geração não é tratada como concluída.
- Evidência de cálculo por datetime para operações inequívocas com timestamps ISO e offsets explícitos.
- Raciocínio separado por função e identificador explícito da ferramenta nas propostas.

## Configuração de raciocínio

```dotenv
OLLAMA_REASONING=false
OLLAMA_STRUCTURED_REASONING=true
OLLAMA_VISION_REASONING=true
OLLAMA_TOOL_REASONING=false
```

Conversa comum usa modo rápido. JSON solicitado e visão podem usar raciocínio, com orçamento de saída maior. A escolha de ferramentas usa modo rápido, com limites de chamadas/passos/tempo. Cálculos de data já verificados não repetem raciocínio caro. Esta separação melhora o equilíbrio observado; não garante acerto nem latência fixa. Algumas respostas complexas chegaram a dezenas de segundos.

## Segurança e limites

Não foram acrescentadas rotas sem autenticação nem ativado executor arbitrário. As alterações reutilizam os limites/permissões do chat e das ferramentas. Datas sem offset, operações ambíguas ou múltiplos timestamps não recebem uma suposição de timezone. O cálculo usa datetime, sem eval, shell ou SQL dinâmico. Não é um motor geral de datas em linguagem natural.

Índice de memória permanece read-only; notas canónicas não são alteradas pela pesquisa. Fontes fora da raiz ou excluídas pela política de notas não são abertas. Documentos com credenciais reconhecíveis são omitidos. A verificação é limitada e não demonstra ausência universal de segredos em todos os documentos.

Conteúdo privado continua restrito ao processamento local configurado. Não se declara contenção global de rede do processo, isolamento do executor legado ou validação em produção. A escrita canónica, integração Immich/calendário e manutenção SQL por conector continuam pendentes.

Resultados brutos, manifestos, hashes de código/modelo e a matriz dos 50 casos estão no dossiê local, fora do Git. A próxima avaliação independente deve usar novos casos para medir generalização.

## Implementação posterior à medição

[Integrações privadas e recuperação](INTEGRACOES-PRIVADAS.md) acrescenta escolha de álbum Immich, evidências incrementais, escrita canônica revisada, CalDAV, fluxo conjunto de memória/agenda, restauração aprovada e laboratório SQLite. A situação das 11 tarefas está nesse guia. PITR continua sem executor; conectores reais aguardam configuração/piloto. Os 39/50 permanecem históricos, sem transformar testes simulados em nova pontuação.
