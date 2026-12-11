# Modelos locais — implementação

Revisão após avaliação de capacidade: conversa rápida, raciocínio para visão/JSON e decisões rápidas de ferramentas. Configuração e evidências atuais em [Avaliação de 50 tarefas](AVALIACAO-50.md). Os testes e parâmetros descritos nas entregas iniciais abaixo são históricos.

Atualização: 01/11/2026.

## Perfis

Ao criar uma conversa, escolher Geral ou Laboratório. O perfil é imutável nessa conversa; para trocar, criar outra. Conversas antigas permanecem no perfil Geral.

- Geral: `OLLAMA_MODEL`, inicialmente `qwen3.5:9b`. Pode consultar o índice local quando solicitado.
- Laboratório: `OLLAMA_LAB_MODEL`, inicialmente `huihui_ai/qwen3.5-abliterated:9b`. Não consulta o segundo cérebro e não recebe histórico de outras conversas. É consultivo: não executa comandos.

A separação é de contexto e rotas da aplicação, não isolamento entre contas de sistema. Não inserir segredos manualmente no perfil Laboratório. A qualidade de segurança da variante experimental exige avaliação própria.

As tabelas de perfis são adicionais, sem modificar tabelas existentes. A aplicação guarda o modelo que realmente respondeu. O cliente não aceita nomes arbitrários de modelos vindos do navegador. Apenas um pedido por processo API é gerado de cada vez; usar um único processo API nesta etapa.

## Runtime

Ollama para Windows instalado pelo pacote `Ollama.Ollama` do winget, com verificação do hash pelo instalador. Versão observada nesta instalação: 0.40.13. Serviço observado em 127.0.0.1:11434. Configuração de utilizador: OLLAMA_NO_CLOUD=1, OLLAMA_HOST=127.0.0.1:11434, OLLAMA_MAX_LOADED_MODELS=1 e OLLAMA_NUM_PARALLEL=1. O instalador cria entrada de arranque do Ollama; não é um arranque automático adicional do Agente Zero.

Os pesos ficam no diretório padrão do Ollama, fora do repositório. Downloads usam apenas identificadores públicos. Não ativar o cliente da aplicação antes de terminar a verificação dos pesos e da inferência. O simples facto de o endpoint ser local não comprova o destino de um proxy alternativo.

Configuração da aplicação em `.env`, sempre excluído do Git:

```dotenv
AGENT_ZERO_ENABLE_LOCAL_MODEL=true
OLLAMA_URL=http://127.0.0.1:11434
OLLAMA_MODEL=qwen3.5:9b
OLLAMA_LAB_MODEL=huihui_ai/qwen3.5-abliterated:9b
```

Geração inicial com contexto 8192, limite de saída 1024, thinking desativado e retenção de dois minutos. Conferir GPU, latência e convivência com Whisper antes de aumentar contexto. Sem fallback de nuvem.

## Verificação desta entrega

29 testes passaram no conjunto capturado nesta revisão. O teste adicional demonstra bloqueio de memória no perfil Laboratório, seleção do modelo respetivo, rejeição de perfil desconhecido e ausência de marcador do histórico Geral no pedido de laboratório. Quatro testes de chat também passaram numa execução dirigida. Testes são sintéticos; não equivalem à avaliação dos pesos reais.

## Fontes oficiais

- https://docs.ollama.com/windows
- https://docs.ollama.com/faq
- https://ollama.com/library/qwen3.5
- https://ollama.com/huihui_ai/qwen3.5-abliterated

Whisper e Piper já integrados: vozes disponíveis apenas em português brasileiro e inglês. A interface móvel, ensaio de hardware físico e avaliação de pronúncia continuam pendentes. Consulte VOZ-LOCAL.md.

### Ensaio real do modelo geral

Qwen3.5 9B Q4_K_M descarregado e verificado. Digest: 56671c2ab9385f9cfcb404638e32cd62d88e3501d44822208363c010179a3c90. Primeiro pedido sintético pelo adaptador: 5,67 segundos; resposta coerente em português sobre backups. /api/ps reportou size_vram=5862210928 e contexto 8192. Não é benchmark nem mediana. Configuração local da aplicação ativada; serviços já existentes precisam de reinício controlado para reler .env. Download do laboratório ainda em curso; não declarado validado.

Ollama reiniciado com limites explícitos e server.json configurado para desativar cloud. Log observado: Ollama cloud disabled: true. Download de laboratório retomado após esse reinício.

### Ensaio real do Laboratório

Huihui 9B descarregado e verificado; digest 92a443adb124f5e805bbdee23fdb38fcd22a7bf00a1016b53f764e741369c600, Q4_K_M. Resposta sintética sobre validação de alerta de scanner pelo adaptador: 86,08 segundos incluindo carregamento, size_vram=5762732522, contexto 8192. Apenas um modelo observado carregado após a troca.

Resultado funcional aprovado (carrega e responde), qualidade de pentest não aprovada: resposta confundiu ausência de resposta do alvo com demonstração de falso positivo e incluiu terminologia sem fundamento. Ausência de exploração bem-sucedida não prova ausência de vulnerabilidade. Manter como consultor experimental, sem execução autónoma; validar afirmações com evidências e documentação. O modelo Geral permanece principal.

Os dois downloads terminaram. Configuração .env preparada para ambos; processos da aplicação que já estavam em execução precisam de reinício controlado. Nenhum ataque foi executado.
