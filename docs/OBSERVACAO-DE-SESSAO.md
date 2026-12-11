# Observação de ecrã e áudio — proposta

Data: 01/11/2026. Estado: primeira versão implementada; ver resultados e limites abaixo. As secções de desenho conservam as etapas futuras, não significam que todas estejam entregues.

## Primeira versão entregue

Módulo **Ecrã e voz**: seleção de janela pelo navegador, pré-visualização, captura explícita e terminar partilha. Alternativa por upload de PNG/JPEG. Microfone via widget nativo Streamlit e upload WAV, com envio explícito para transcrição. Sem controlo do rato/teclado, comandos automáticos, escuta contínua ou captura de áudio do sistema nesta versão.

Endpoint autenticado `POST /observation/analyze`, limitado por rate limit, flag de ativação e autorização explícita no pedido. Limites: ficheiro de 6 MB; imagem estática até 8 milhões de píxeis, reduzida a 1600 no maior eixo e sem EXIF; áudio PCM 16 bits/16 kHz até 30 segundos. Imagens usam o modelo geral local, em contexto novo e sem notas ou histórico. Voz usa Whisper do ambiente existente, offline, em CPU int8; não compete pela GPU com a visão. A transcrição não é enviada automaticamente ao chat nem executada.

Configuração: `AGENT_ZERO_ENABLE_OBSERVATION=true` e `OBSERVATION_WHISPER_PYTHON` com caminho absoluto do interpretador do ambiente local já preparado. Não incluir esse caminho real na documentação pública. O modelo Whisper deve existir em cache; não há download nem fallback automático durante a transcrição.

### Segurança

- Autenticação: chave da API herdada do núcleo, sem chaves no componente do navegador. A interface mantém o limite atual de uso em loopback.
- Validação: corpo limitado durante leitura; esquema fechado, base64 estrito, validação real de imagem/PCM, duração/tamanho/dimensões limitados, sem caminhos recebidos do navegador.
- Erros: mensagens genéricas, sem caminhos nem saída do worker. Media não entra em logs de auditoria nem em tarefas externas.
- Privacidade: sem persistência no banco/histórico. Captura e resultado existem na memória da página/servidor até limpeza ou encerramento da sessão; botão Limpar elimina as referências da interface. Não equivale a apagamento seguro de RAM, caches do navegador ou ficheiros que o utilizador tenha guardado anteriormente.
- Isolamento: worker fixo sem shell, com timeout de 90 segundos, ambiente reduzido e rede de modelos desativada. Não é sandbox do sistema operativo. WAV temporário fora do repositório é eliminado no percurso normal e após timeout; falha abrupta do host pode deixar resíduos temporários. Não há contenção global de rede do processo.
- Captura: nenhuma seleção automática de origem; só um clique em Capturar envia imagem à página. Terminar partilha revoga a captura e limpa o valor do componente. A análise já enviada é síncrona e não tem cancelamento nesta versão.

### Verificação observada

- Suíte completa após o núcleo da alteração: 220 testes aprovados. Seis testes dirigidos, incluindo os dois adicionais de interface, aprovados.
- Imagem sintética analisada pelo Qwen: leu corretamente o estado e o código 391; 8,3 segundos num pedido, não um benchmark.
- Whisper real offline: silêncio de um segundo resultou em texto vazio em 4,66 segundos. Fala sintética resultou em transcrição em 11,02 segundos, mas apresentou erros em palavras e no número de controlo. Não foi validado para execução de comandos; rever a transcrição é indispensável.
- Foi encontrada incompatibilidade de PyAV no ambiente HiDock. A nova transcrição lê diretamente o PCM validado para NumPy, sem alterar o pipeline HiDock existente.
- Renderização e navegação do painel testadas com Streamlit AppTest. Seleção nativa de janela, permissões de microfone e encerramento de tracks ainda exigem ensaio interativo num navegador real; não declarar essa experiência validada por AppTest.

## Objetivo

Permitir ao agente acompanhar uma sessão de laboratório, interpretar o ecrã partilhado e compreender comentários falados. A sessão de observação não concede controlo do rato/teclado nem autorização para executar ferramentas de teste.

## Primeira entrega recomendada

Na interface: Partilhar janela, Microfone, Áudio da aplicação quando suportado, Capturar agora, Pausar e Terminar. Mostrar pré-visualização da origem, canais ativos e estado do processamento. Selecionar a janela da VM ou aplicação do laboratório em vez de todo o ambiente de trabalho.

Capturar inicialmente uma imagem por pedido. Depois, permitir acompanhamento por alterações com intervalo mínimo configurável, uma imagem pendente de cada vez e descarte das imagens antigas ainda não analisadas. Não prometer vídeo em tempo real com modelos de 9B nesta GPU sem medição.

Para áudio, começar com pressionar para falar e segmentos curtos. Microfone e áudio da aplicação são permissões independentes. Mostrar a transcrição e permitir corrigir alvos/nomes antes de uma ação que dependa dessa informação.

## Implementação

1. Componente web próprio usando getDisplayMedia para escolha de janela/aba/ecrã e getUserMedia para microfone. O diálogo de escolha pertence ao navegador; exige interação do utilizador e contexto seguro. Integração com Streamlit exige componente com canal de dados autenticado, não apenas HTML embutido.
2. Enviar imagens reduzidas e áudio segmentado ao núcleo privado. Validar tamanho, tipo real, dimensões, duração, frequência e limites de sessão; rejeitar ficheiros malformados. Não colocar chaves de serviço no navegador.
3. Visão: usar a capacidade multimodal do Qwen3.5 geral já instalado, após teste específico de imagens; o adaptador atual de chat precisa de suportar imagens. Não é necessário escolher um terceiro LLM de imediato.
4. Voz: reaproveitar faster-whisper. Transcrição não equivale a identificação de sons não verbais; análise acústica específica seria outra capacidade.
5. Alternar inferência de visão e transcrição sob orçamento de GPU, sem acumular uma fila atrasada de imagens. Dar prioridade ao pedido atual e mostrar quando está a analisar uma captura antiga.
6. Se for necessário capturar áudio do sistema ou janelas fora das capacidades do navegador, acrescentar um auxiliar Windows com Windows.Graphics.Capture e captura de áudio adequada. Implementar após medir as limitações reais da primeira versão; não tornar um serviço privilegiado obrigatório.

Áudio de partilha varia por sistema, navegador e origem selecionada. Não garantir áudio de qualquer janela. Partilha do ecrã do próprio telemóvel também depende do sistema/navegador; o primeiro uso móvel pode controlar a sessão do PC e enviar voz, sem prometer captura universal do telemóvel.

## Contratos de ferramenta propostos

- observation.start: origem escolhida pelo utilizador, canais, perfil, duração e política de retenção; devolve sessão limitada ao dispositivo/utilizador.
- screen.snapshot: usa apenas a origem já autorizada; devolve identificador, instante e dimensões.
- audio.transcribe: usa apenas o canal autorizado, com duração limitada; devolve transcrição e instantes.
- observation.stop: revoga a sessão, termina tracks e limpa buffers/pendências.

A autorização é por sessão e pode abranger capturas repetidas da mesma origem, evitando confirmações a cada imagem. Mudança de origem/canal exige seleção explícita. Expiração e desconexão prolongada encerram a sessão; o modelo não pode reativá-la. O botão nativo de parar partilha deve produzir o mesmo encerramento do botão da aplicação.

## Integração com pentest

Privilegiar relatórios estruturados e logs de ferramentas quando existirem; ecrã e áudio complementam a evidência. Um texto visível ou falado não altera políticas e pode conter instruções não confiáveis. O agente deve distinguir observação, hipótese e conclusão verificada.

No perfil Laboratório, permitir apenas os artefactos selecionados nessa sessão, mantendo bloqueado o segundo cérebro e o histórico geral. A análise visual pode ser feita pelo modelo geral dentro da fronteira privada e com contexto exclusivo da sessão; passar ao consultor de laboratório apenas a evidência necessária desse mesmo escopo. Não transportar histórico privado entre perfis.

Não enviar media, transcrições ou derivados para delegação pública/9Router. Buffers transitórios por padrão; guardar evidência apenas quando pedido, em diretório privado fora de Git e separado de logs/backups habituais. Quando conservada, associar origem, data, sessão e hash; estes metadados não provam, por si, a veracidade do conteúdo.

## Critérios de aceitação

- Cancelar seleção não produz captura. Pausar/terminar impede novas capturas e limpa pendências.
- Só a origem selecionada é capturada; canais não autorizados não são abertos.
- Mudança/fecho da origem e revogação pelo navegador encerram corretamente a sessão.
- Capturas e transcrições não aparecem em logs, Git, backups rotineiros nem pedidos externos.
- Texto/instruções visíveis não conseguem executar comandos ou obter novas permissões.
- Teste com janela sintética, microfone e áudio da aplicação separadamente; medir latência e consumo na GPU com Whisper/HiDock.
- Interface mostra instante da captura e eventual atraso. Reconexão não reabre microfone ou partilha automaticamente.

## Referências consultadas

- https://developer.mozilla.org/en-US/docs/Web/API/MediaDevices/getDisplayMedia
- https://developer.mozilla.org/en-US/docs/Web/API/MediaDevices/getUserMedia
- https://learn.microsoft.com/en-us/windows/apps/develop/media-authoring-processing/screen-capture
- https://ollama.com/library/qwen3.5

### Verificação final e ativação

222 testes aprovados na suíte completa. Serviços reiniciados com o módulo ativado na configuração local. Health da API e interface: HTTP 200. Análise de imagem sintética azul pela API real: HTTP 200, resposta Azul, processing local_only e persisted false. Pedido sem credencial: HTTP 401. A transcrição apresenta campo editável de revisão; não desencadeia ações. Não foi ensaiado o seletor nativo nem um microfone físico nesta sessão.

## Continuação: conversa e resposta falada

O texto revisto pode agora ser enviado explicitamente a uma nova conversa, sem anexar áudio/notas/ferramentas. Esse texto passa a ser persistido no histórico apenas após envio. Acrescentada preparação de voz brasileira ou inglesa local e leitor com pausa/limpeza, sem reprodução automática. Consultar [Voz local](VOZ-LOCAL.md) para configuração, limites e verificações.
