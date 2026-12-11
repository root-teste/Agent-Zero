# Wazuh no chat: leitura atual, sem inferência de segurança total

## Problema corrigido

O chat procurava a pergunta nas notas e enviava a ausência de resultados ao modelo. Isso não consultava a Wazuh. Agora perguntas sobre o estado dos sistemas/agentes na Wazuh, na conversa Geral, usam um conector de leitura e uma resposta determinística com origem e hora. Não dependem da caixa de pesquisa do segundo cérebro nem do modelo local estar disponível.

O conector não envia a pergunta, as notas ou o histórico a outro agente. O perfil Laboratório não recebe a telemetria interna: solicita usar a conversa Geral. Uma indisponibilidade da fonte é informada diretamente, sem usar notas antigas como prova de estado atual.

## Transporte desta implementação

Foi reutilizado o acesso SSH com chave e host key já conhecidos ao Proxmox, e o QEMU Guest Agent da VM de aplicações. Nenhuma senha de Wazuh foi copiada para a aplicação. O destino, VM e container são configurações do servidor, não argumentos do chat.

A allowlist contém apenas duas consultas:

- `agent_control -l`: lista de agentes e conectividade.
- `wazuh-control status`: estado dos componentes do manager.

O processo usa SSH sem interação e com verificação obrigatória da host key, sem shell local. Os campos configuráveis são validados antes de construir o comando remoto. Não há campo de comando livre nem operações de restart, configuração, bloqueio ou alteração de agentes. Chamadas têm timeout, há deteção de saída truncada/incompatível e consultas simultâneas são limitadas.

A identidade SSH existente possui autoridade maior que a allowlist da aplicação. Isto é uma restrição do conector, não RBAC remoto nem isolamento de uma chave root. Um utilizador/token dedicado de leitura e API nativa são a evolução recomendada antes de expandir a integração ou expor o núcleo. Nenhuma identidade, chave ou permissão remota foi alterada neste trabalho.

## Interpretação

O manager local ID 000 é separado dos agentes dos sistemas. Cada agente externo é mostrado com ID e estado. Um agente desligado indica lacuna de monitorização; não prova que o host esteja desligado ou comprometido.

Alguns módulos opcionais do manager podem estar parados num ambiente standalone. O conector avalia explicitamente o conjunto de componentes principais; não converte automaticamente todo processo opcional parado em falha.

Este conector **não** pesquisa alertas, CVEs, índices, dashboards, SCA ou todos os serviços do host. Não responde “tudo seguro” com base em agentes ativos. O estado tem hora de recolha e não é uma garantia futura.

## Configuração

```dotenv
AGENT_ZERO_ENABLE_WAZUH=false
WAZUH_SSH_TARGET=
WAZUH_VM_ID=
WAZUH_CONTAINER=
```

As configurações reais ficam apenas no `.env` ignorado pelo Git. Na interface há também a ferramenta `wazuh.status`, quando a integração está ativa. O respetivo resultado é interno e não pode ser anexado ao canal de subtarefas públicas.

## Fontes

- [Wazuh agent_control](https://documentation.wazuh.com/current/user-manual/reference/tools/agent-control.html).
- [Wazuh wazuh-control](https://documentation.wazuh.com/current/user-manual/reference/tools/wazuh-control.html).

A consulta de disponibilidade não é uma auditoria de vulnerabilidades. O estado real do laboratório é registado apenas nos destinos privados, não neste documento público.
