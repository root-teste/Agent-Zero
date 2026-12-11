# Direção do Agente Zero — consolidação (01/11/2026)

## Decisão atual: núcleo local e especialista externo controlado

O proprietário aprovou iniciar esta arquitetura mantendo dados privados locais e a API externa desligada até escolher fornecedor. O plano e os limites da primeira implementação estão em [ORQUESTRACAO-LOCAL.md](ORQUESTRACAO-LOCAL.md). Paperclip será avaliado como gestão opcional de trabalho público, sem substituir permissões, aprovações e estado canónico local. As secções abaixo preservam o histórico; esta decisão orienta a próxima integração externa.

Base: revisão externa de direção (GPT) confrontada com o código e a configuração atuais. Cada ponto foi verificado; os corrigidos estão marcados.

## Estado verificado

- Suíte: 189 testes passam. Muitos usam modelos e conectores simulados: comprovam contratos, não qualidade de decisão nem contenção de rede.
- API e painel escutam só em 127.0.0.1. Ollama também.
- Modelos locais disponíveis; worker WSL não ativado; delegação externa desligada, sem destino.
- Agenda do agente ativa (flag no `.env`); scripts legados desligados.

## Correções feitas nesta revisão

| Ponto | Antes | Agora |
| --- | --- | --- |
| README: "dados privados nunca saem" | Afirmação absoluta, sem prova de contenção de saída | Texto limitado ao que a aplicação faz; limitação explícita |
| README: "Sandbox isolado" no diagrama | Sugeria isolamento que não existe | Rotulado como executor legado, não isolado |
| README: `/delegation/prepare` | Rota inexistente | `/delegations` |
| Plano WSL: "partilha o kernel do Windows" | Incorreto | WSL2 tem kernel Linux próprio numa VM leve; partilha hardware e rede |
| Plano WSL: `.wslconfig` | Não dizia que é global | Afeta todas as distribuições WSL2 |
| Agenda interrompida | Ficava ativa e repetia a ocorrência seguinte | Pausa até revisão; retomar é uma decisão humana |
| Nota de triagem | Wikilink para pasta, que a auditoria rejeita | Caminho em texto simples |

## Pontos confirmados que continuam abertos

1. **Wazuh com root.** O conector usa SSH como `root` no Proxmox e executa `qm guest exec`. Isto é privilégio administrativo amplo, contrário ao menor privilégio. Correção proposta: conta de serviço no Proxmox com permissão apenas para executar o comando de leitura necessário. Não alterado: exige decisão de infraestrutura.
2. **Executor legado sem isolamento.** `agent/executor.py` executa Python por subprocesso no ambiente do processo. Continua desligado por defeito. Não deve ser ativado antes do worker isolado.
3. **Contenção de saída global não provada.** O canal público é restrito, mas não há bloqueio de rede do processo principal.
4. **Painel Streamlit sem login.** A autenticação opcional (`UI_AUTH_ENABLED`) protege a API, não o painel. Enquanto o painel estiver em loopback, o risco é local. Não expor por túnel ou proxy.
5. **Auditoria global não declarada.** A auditoria de ligações não corre nesta sessão de forma completa (falha no Windows PowerShell 5 por `GetRelativePath`). Não há declaração de auditoria limpa.

## Recomendações da revisão aceites

- **Prioridade 1 — operação completa e observável.** O próximo marco que mede progresso real é o fluxo de incidente: um agente de monitorização deixou de comunicar. O Agente Zero consulta a fonte, recolhe diagnóstico de leitura, explica a evidência, propõe uma ação específica e reversível, espera aprovação, executa por conector limitado, verifica a recuperação e regista o resultado na nota canónica, sem exportar dados privados. Ainda não implementado: depende da escolha do monitor e da conta de serviço da Wazuh.
- **Worker WSL:** construir e testar uma distribuição dedicada ou VM de laboratório antes de qualquer execução. Destinos iniciais: apenas o broker de jobs, em endereço e porta explícitos. Sem internet geral, LAN, SMB/NFS, segundo cérebro, bancos, 9Router ou SSH administrativo.
- **Agentes externos:** primeiro piloto com um único especialista, via canal público existente, pacote sintético ou público, schema de resposta e orçamento de uma chamada. Geral e laboratório continuam locais.
- **Escrita no sistema:** leituras automáticas dentro do catálogo; escritas com host, recurso, ação, argumentos, pré e pós-condição, recuperação e validade definidos. Aprovar um backup não autoriza outro tipo de escrita. Firewall, DNS, utilizadores, volumes, exclusões, hipervisor, segredos e publicação exigem aprovação própria.

## Não aceito da revisão

- Priorizar agora IoT, câmaras e modelos sem recusas. O código já separa estes módulos e não estão no caminho crítico. Ficam pausados.
- Tratar "menos recusas" como ganho de precisão. A decisão de ferramenta e autorização cabe ao servidor e é avaliada com casos conhecidos.

## Ordem

1. Consolidar: versão reproduzível, documentação corrigida (feito parcialmente), separação de documentos privados. Objetivos/checkpoints e medições locais entregues na revisão 7; ver atualização abaixo.
2. Conta de serviço limitada para a Wazuh no lugar de root (decisão do proprietário).
3. Fluxo de incidente com conector limitado, com aprovação e verificação.
4. Worker WSL de homologação, sem execução de código até revisão.
5. Primeiro especialista externo com pacote público.
6. Medição em laboratório de escolha de ferramenta, falsos positivos e remediação. Só depois, ampliar autonomia.

## Decisões pendentes do proprietário

- Aprovar a conta de serviço para a Wazuh no Proxmox (substitui root).
- Escolher o monitor do incidente-piloto.
- Destinos do worker WSL (se algum).
- Especialista externo, se e quando houver conta/API autorizada.
- Ativar login no painel (palavra-passe e segredo de sessão).


## Consolidação complementar — 01/11/2026

Após o pedido de rever e prosseguir, foram implementados resultado verificado das ações, revisão humana persistente antes de retomar agendas incertas, proteção contra ocorrências sobrepostas/conclusões tardias e limites globais de capacidade do laço local. A migração aditiva atual é 5. O ciclo de paragem/arranque Windows e o diretório de dados foram consolidados; cópias históricas foram preservadas. Os testes agora isolam também os backups.

Validação: 223 testes da suíte completa e, após o último ajuste de configuração inicial, 37 testes afetados passaram. Estado operacional e limites desta entrega em [CONSOLIDACAO-INTERNA.md](CONSOLIDACAO-INTERNA.md). Isto complementa a observação histórica de 189 testes acima. As alterações paralelas Wazuh/observação não constituem comprovação de operação remota ou captura real nesta entrega.

## Primeiro passo do fluxo de incidente — 01/11/2026

Triagem determinística de monitorização implementada como ferramenta `wazuh.triage`, rota autenticada e botão Wazuh. Organiza evidência e verificações de leitura, valida idade/consistência e mantém explícita a cobertura incompleta. Não remedeia nem presume segurança. Suíte: 250 testes passaram. A configuração real do conector continua pendente. Ver [TRIAGEM-DE-INCIDENTES.md](TRIAGEM-DE-INCIDENTES.md).


## Objetivos e medições aplicados — 01/11/2026

Implementados estado persistente por objetivo do laço de ferramentas, plano operacional curto com orçamento por pedido, critérios de conclusão, checkpoints de leitura/propostas, retoma explícita e bloqueio de propostas já registadas nesse objetivo. Resposta gerada não equivale a conclusão: o proprietário confirma o critério e o servidor bloqueia pendências/efeitos incertos. O arranque interrompe conservadoramente objetivos em execução e não os retoma automaticamente.

Implementada medição local de chamadas/tentativas de transporte, tempo e contagens reportadas pelo Ollama, sem prompts/respostas em telemetria. Valores ausentes ficam desconhecidos, e falhas de gravação são sinalizadas. Há plano fixo operacional, não decomposição semântica automática, limite global de tokens ou prova de reaproveitamento de KV cache.

Revisão aditiva 7 aplicada após backup fora do OneDrive e verificação das contagens nas 17 tabelas existentes. API e web HTTP 200; rotas sem chave HTTP 401. Fluxo de criar/consultar/confirmar/remover objetivo sintético verificado sem chamar modelo ou ferramenta. Scripts e delegação externa continuam desligados.

Validação: 340 testes passaram na suíte completa; após o ajuste da apresentação do objetivo original, 21 testes afetados passaram. Os avisos restantes são de descontinuação. O próximo avanço de infraestrutura continua dependente da conta/configuração Wazuh de leitura e escopo de remediação explícito. Worker WSL, fornecedores externos e controlo global de GPU não foram ativados. [Contrato de objetivos e medições](OBJETIVOS-E-MEDICOES.md).
