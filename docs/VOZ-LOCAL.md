# Conversa por voz local

Atualização bilíngue: português brasileiro e inglês. No leitor, **Automático — acompanhar a resposta** é o padrão: texto em inglês usa a voz inglesa e texto em português usa a brasileira. O seletor permite uma escolha manual quando necessário. Na gravação, escolher deteção automática, português ou inglês. O chat segue o idioma do pedido e usa português brasileiro quando não há preferência clara.

Implementação: 01/11/2026. Complementa OBSERVACAO-DE-SESSAO.md.

## Utilização

1. Abrir **Ecrã e voz**, selecionar Voz e gravar um excerto de até 30 segundos ou carregar WAV compatível.
2. Autorizar a transcrição local e analisar. Rever e corrigir o texto apresentado.
3. Escolher Geral ou Laboratório e premir **Enviar texto revisto ao agente**. Cria uma conversa nova, sem anexar áudio, notas ou ferramentas. O texto revisto e a resposta passam a constar do histórico dessa conversa.
4. Premir **Preparar resposta falada** e reproduzir no leitor. Pode pausar e limpar o áudio. **Abrir conversa** permite continuar pelo Canal privado.

No Canal privado e na análise de imagens também é possível preparar a resposta falada. Não há reprodução automática ou escuta permanente. A preparação de áudio é um pedido explícito, separado do envio de texto. Respostas longas têm apenas os primeiros 1200 caracteres lidos; a interface informa o limite.

Uma transcrição só é enviada uma vez por resultado na sessão da interface. Reruns não repetem o envio. Uma falha de comunicação deixa o envio por confirmar: consultar a conversa antes de repetir. Isto não é idempotência durável entre navegadores, reinícios ou pedidos HTTP diretos. Depois de Limpar, o utilizador pode iniciar outro pedido; verificar efeitos prévios continua necessário.

## Síntese e configuração

Piper 1.8.0 instalado num ambiente próprio fora do repositório, com dependências registadas em requirements/voice-lock.txt. Usa CPU e ONNX Runtime, sem descarregar pesos nem recorrer à nuvem durante o pedido. Não modifica o ambiente Whisper/HiDock.

```dotenv
AGENT_ZERO_ENABLE_SPEECH=false
SPEECH_PYTHON=
SPEECH_MODEL=
SPEECH_MODEL_EN=
```

Para ativar uma instalação preparada, definir true e caminhos absolutos para o interpretador desse ambiente e o ficheiro .onnx. O ficheiro .onnx.json correspondente deve existir ao lado. Reiniciar os serviços para reler a configuração. Os caminhos reais são privados e não entram no Git.

Voz selecionada: **pt_BR-faber-medium** (português do Brasil), um locutor, 22050 Hz. Fonte: rhasspy/piper-voices, revisão `b4e358ffcb232591bf73a540e70f7de528e4174a`.

Inglês: **en_US-lessac-medium**, um locutor, 22050 Hz, da mesma revisão. `SPEECH_MODEL` configura a voz brasileira; `SPEECH_MODEL_EN`, a inglesa. A API aceita `language: auto` (padrão), `pt-BR` ou `en-US`; idioma inválido é rejeitado. O modo automático resolve o idioma no servidor e devolve o efetivo em Content-Language. Não usa voz brasileira silenciosamente quando faltam os pesos ingleses. O áudio em cache na página é associado ao modelo e ao idioma, evitando reproduzir uma voz antiga depois de trocar a seleção.

| Ficheiro inglês | SHA256 |
| --- | --- |
| en_US-lessac-medium.onnx | 5efe09e69902187827af646e1a6e9d269dee769f9877d17b16b1b46eeaaf019f |
| en_US-lessac-medium.onnx.json | efe19c417bed055f2d69908248c6ba650fa135bc868b0e6abb3da181dab690a0 |

O Whisper já não força português: recebe `audio_language: auto`, `pt` ou `en` e devolve o idioma detetado. A deteção automática pode falhar em excertos curtos ou mistos; o seletor permite corrigir essa escolha. O áudio não é traduzido automaticamente.

As duas vozes são modelos monolíngues diferentes, não a mesma identidade de voz bilíngue. O modo automático escolhe o idioma dominante da resposta; não há alternância de voz a cada frase de um texto misto. A escolha da voz não traduz o texto: pedir a resposta no idioma desejado. Fluência, sotaque e pronúncia de termos técnicos exigem avaliação auditiva; síntese bem-sucedida não prova perfeição linguística.

| Ficheiro | SHA256 |
| --- | --- |
| pt_BR-faber-medium.onnx | 858555e3a064209c57088fe6bd70c4c3dc54d03eaa00c45d5ecaf43a33f95aa7 |
| pt_BR-faber-medium.onnx.json | 7e694de195ae3fc36dd732c445eb04fb49b649854893cb5506b978f0d50a1d6f |

Motor Piper sob GPL-3.0. A ficha da voz descreve o dataset como CC0; consultar as licenças dos artefactos na sua origem antes de redistribuir. Pesos e ambiente não fazem parte desta entrega de código.

## Segurança

- Autenticação: `POST /speech/synthesize` herda autenticação global da API; rate limit de geração e uma síntese simultânea por processo. Interface permanece em loopback.
- Validação: esquema fechado com consentimento, texto até 1200 caracteres, corpo até 12000 bytes, apenas o modelo configurado pelo servidor. O browser não escolhe paths ou executáveis.
- Limites: worker fixo, sem shell, 60 segundos de timeout, áudio até 90 segundos e 8 MB. Não executa o texto como código.
- Erros: respostas genéricas, sem caminhos ou stdout/stderr do worker.
- Privacidade: texto enviado ao worker por stdin; WAV devolvido por stdout e HTTP sem cache. Sem ficheiro de texto/áudio no serviço, sem persistência no banco ou logs. A interface mantém um áudio preparado na sua sessão até limpeza/encerramento, substituindo o anterior. Download manual pelo utilizador e cópias do navegador não são controlados por esta retenção.
- Isolamento: ambiente reduzido sem as credenciais do núcleo, mas não é sandbox do sistema operativo nem contenção de rede global. O worker usa ficheiros locais fixos e não tem função de download.
- A passagem da transcrição ao chat é explícita e conserva as restrições dos perfis. Memória e ferramentas desativadas nesse pedido. Não é autorização para executar ações pelo conteúdo da gravação.

## Verificação

- Piper real gerou áudio de uma frase de teste: 4,67 segundos de processamento, 3,48 segundos de áudio, WAV mono de 16 bits a 22050 Hz, com sinal. Uma amostra não é benchmark nem validação auditiva de pronúncia.
- Testes cobrem autenticação, consentimento, limites, falta de configuração, erro genérico, passagem do texto por stdin sem credenciais, envio da transcrição corrigida uma única vez na sessão e ausência de síntese automática.
- Permissões do microfone, reprodução em hardware e preferência de timbre ainda exigem ensaio interativo com o utilizador.

## Referências

- https://github.com/OHF-Voice/piper1-gpl
- https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/API_PYTHON.md
- https://huggingface.co/rhasspy/piper-voices/tree/b4e358ffcb232591bf73a540e70f7de528e4174a/pt/pt_BR/faber/medium

### Ativação e verificação final

Síntese ativada na configuração local e serviços reiniciados. 229 testes passaram na suíte completa. API real devolveu HTTP 200 com WAV mono/22050 Hz, 2,33 segundos de áudio em 3,27 segundos de processamento, Cache-Control no-store. Pedido sem credencial devolveu HTTP 401. API e interface saudáveis (HTTP 200). Qualidade auditiva em dispositivo físico continua por ensaiar.

### Preferência de voz corrigida

Em 01/11/2026 o utilizador escolheu voz brasileira. Substituída a seleção anterior de Portugal por pt_BR-faber-medium; os ensaios cronológicos anteriores referem-se à voz então instalada. A configuração ativa foi atualizada. A chave de áudio da interface inclui o modelo para não reapresentar uma síntese antiga como sendo da voz nova.

Ensaio da voz brasileira pela API real: HTTP 200; 3.36 segundos de processamento, 3.73 segundos de áudio mono a 22050 Hz. Servidor reiniciado com a voz brasileira. Pronúncia ainda sujeita à avaliação do utilizador.

### Validação bilíngue — 01/11/2026

232 testes passaram. Ensaios sintéticos locais, sem banco/histórico: Faber gerou 5,11 segundos de português em 3,70 segundos; Lessac gerou 4,91 segundos de inglês em 3,41 segundos. Whisper em modo auto identificou pt e en e transcreveu corretamente as duas frases selecionadas; respetivos tempos 19,05 e 20,69 segundos em CPU, incluindo carregamento. Isto não é avaliação geral de acurácia nem conversação em tempo real.

Qwen respondeu em português brasileiro e inglês aos pedidos de teste. Serviços reiniciados e APIs reais de síntese verificadas: HTTP 200 e Content-Language correto nos dois idiomas. Não avaliada a qualidade auditiva em hardware físico.

A voz inglesa tem ficha própria de dataset/licença: https://huggingface.co/rhasspy/piper-voices/blob/b4e358ffcb232591bf73a540e70f7de528e4174a/en/en_US/lessac/medium/MODEL_CARD . A referência CC0 acima aplica-se ao dataset descrito na ficha brasileira, não ao dataset Lessac.

### Vozes mantidas

A pedido do usuário, removidos os pesos e a configuração da antiga voz de Portugal do diretório local de vozes. Permanecem apenas pt_BR-faber-medium e en_US-lessac-medium. A interface e a API só oferecem pt-BR e en-US; não existe fallback para voz de Portugal.

## Troca automática de voz — 01/11/2026

Quando o usuário pede inglês e o agente responde em inglês, não é preciso mudar o seletor: a síntese escolhe en-US. Português usa exclusivamente pt-BR. A opção manual prevalece sobre a deteção e não é modificada silenciosamente. A preparação e a reprodução de áudio continuam a ser iniciadas pelo utilizador; automático refere-se à escolha da voz.

Classificação inteiramente local com langdetect 1.0.9, perfis incluídos no pacote e seed determinística. Não consulta outra IA, não descarrega modelos durante pedidos e não guarda cache de textos classificados. Apenas perfis linguísticos ficam residentes. Blocos de código, código inline e URLs são retirados do texto usado para deteção; o texto original continua a ser sintetizado.

Usa voz inglesa quando o classificador identifica inglês acima do limiar de seleção; cumprimentos ingleses comuns têm tratamento explícito. Em conteúdo ambíguo, numérico ou não suportado, usa pt-BR. O limiar não é uma garantia de acurácia. Textos muito curtos e mistos podem exigir correção manual. Não há voz de Portugal nem fallback silencioso de inglês para português quando falta um modelo.

Fonte do classificador: https://github.com/Mimino666/langdetect . Dependência incluída em requirements/base.txt e requirements/lock.txt, sem alterar o ambiente Piper.

Verificação final: 259 testes aprovados na suíte completa e serviços reiniciados. Ensaio real sem informar language à API: pedido de inglês ao Qwen gerou resposta inglesa e síntese en-US (HTTP 200, 7,62 s de áudio); pedido de português brasileiro gerou resposta portuguesa e síntese pt-BR (HTTP 200, 6,84 s de áudio). Testes de interface verificaram modo automático como padrão e precedência da seleção manual.
