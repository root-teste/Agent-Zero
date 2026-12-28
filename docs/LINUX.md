# Agente Zero no Linux

Plataforma de referência: Ubuntu/Kubuntu 26.04 (KDE Plasma em Wayland), Python 3.14 e GPU NVIDIA com CUDA para o modelo local. O código continua compatível com Windows; as diferenças estão nas tabelas abaixo.

## Instalar

```bash
git clone https://github.com/root-teste/Agent-Zero.git
cd Agent-Zero
python3 -m venv .venv
.venv/bin/pip install -r requirements/lock.txt
.venv/bin/python -m core.setup                 # cria .env (600) e ~/.local/share/agent-zero (700)
# opcional, com um vault Obsidian como base de conhecimento:
# .venv/bin/python -m core.setup --brain ~/caminho/do/vault
```

`core.setup` gera uma chave de API nova e deixa desligados a execução de scripts, a agenda e o modelo local. Tudo o que é específico do ambiente (endereços, chaves e pastas) fica no `.env`, que nunca é versionado.

## Iniciar e parar

| Windows | Linux | O que faz |
|---|---|---|
| `.\Iniciar.ps1` | `./iniciar.sh` | API em `127.0.0.1:8000`, com a manutenção pendente aplicada antes |
| `.\Parar.ps1` | `./parar.sh` | Para só os processos que o `iniciar.sh` registrou |
| `.\scripts\windows\Iniciar-Chat.ps1` | `./scripts/linux/iniciar-chat.sh` | Chat do agente no terminal (`az chat`) |
| `.\scripts\windows\Iniciar-MCP.ps1` | `./scripts/linux/iniciar-mcp.sh` | Servidor MCP em `127.0.0.1:8077` |
| `.\scripts\windows\Iniciar-Gateway.ps1` | `./scripts/linux/iniciar-gateway.sh` | Gateway autenticado do modelo local em `127.0.0.1:8079` |
| `.\scripts\windows\Iniciar-NodeHub.ps1` | `./scripts/linux/iniciar-nodehub.sh` | Node Hub; **escuta na rede local** (`0.0.0.0:8078`) |
| `.\scripts\windows\Iniciar-Sentinela.ps1` | `./scripts/linux/iniciar-sentinela.sh` | Sentinela de arquivos e do lab |
| `.\scripts\windows\Instalar-Autostart.ps1` | `./scripts/linux/instalar-autostart.sh` | Unidades `systemd --user` |

O `parar.sh` (`core/stop.py`) confere cada processo em `/proc` antes de encerrá-lo: projeto, Python da `.venv`, comando `-m uvicorn core.main:app`, pasta de trabalho e hora de início (proteção contra reuso de PID). Se algum não bater, nada é parado.

```bash
ss -ltnp | grep 8000      # deve mostrar só 127.0.0.1:8000
curl -s -H "x-api-key: $(grep ^SYSTEM_API_KEY= .env | cut -d= -f2-)" http://127.0.0.1:8000/health
```

## Início automático (opcional)

```bash
./scripts/linux/instalar-autostart.sh --mostrar                  # mostra as unidades sem gravar
./scripts/linux/instalar-autostart.sh --ativar --somente api
./scripts/linux/instalar-autostart.sh --remover
```

A unidade `api` depende do `ollama.service` (`Wants`/`After`), aplica a manutenção pendente em `ExecStartPre` e sobe o Uvicorn só em `127.0.0.1`. Com ela ativa, controle a API por `systemctl --user restart|stop agent-zero-api`, não pelo `iniciar.sh`, para os dois não disputarem a porta 8000. O Node Hub fica fora do padrão porque escuta na rede.

## Modelo local (Ollama)

O Ollama pode rodar sem privilégios de administrador, como serviço do usuário. Exemplo de `~/.config/systemd/user/ollama.service`:

```ini
[Service]
ExecStart=%h/.local/opt/ollama/bin/ollama serve
Environment=OLLAMA_HOST=127.0.0.1:11434
Environment=OLLAMA_NO_CLOUD=1
Environment=OLLAMA_MAX_LOADED_MODELS=1
Environment=OLLAMA_NUM_PARALLEL=1
Restart=on-failure
UMask=0077
NoNewPrivileges=yes

[Install]
WantedBy=default.target
```

Baixe o pacote oficial e confira o SHA-256 publicado antes de extrair.

| Perfil | Variável | Padrão | Uso |
|---|---|---|---|
| Geral | `OLLAMA_MODEL` | `qwen3.5:9b` | Agente com ferramentas e memória |
| Laboratório | `OLLAMA_LAB_MODEL` | `huihui_ai/qwen3.5-abliterated:9b` | Consultivo: sem ferramentas, sem memória e sem acesso à base de conhecimento |

`OLLAMA_NUM_PREDICT` define o limite de saída (padrão 1024, de 256 a 8192). Respostas longas, comuns no perfil Laboratório, pedem 4096.

Quando o parser de ferramentas do Ollama não consegue interpretar a chamada gerada pelo modelo (HTTP 500), o agente refaz só aquela etapa em modo JSON, em vez de interromper o pedido.

## Cofre de credenciais

No Windows o cofre usa DPAPI. No Linux usa o **Secret Service** da sessão (KWallet no KDE, GNOME Keyring no GNOME), pela biblioteca `keyring`:

- cada conexão é um segredo `agent-zero/<nome>`; nada vai para o disco do projeto;
- só são aceitos os backends `SecretService` e `libsecret`. Backends em texto claro, nulos ou desconhecidos são recusados, e a conexão aparece como não configurada;
- sem sessão gráfica com a carteira destravada (por exemplo, em SSH), o cofre fica indisponível e falha fechado.

Chaves de serviços do lab:

```bash
.venv/bin/python -m core.lab.lab_keys set NINEROUTER_API_KEY   # pede o valor sem eco
.venv/bin/python -m core.lab.lab_keys set PAPERCLIP_API_KEY
.venv/bin/python -m core.lab.lab_keys status                   # mostra a origem (.env ou cofre), nunca o valor
.venv/bin/python -m core.lab.lab_keys test                     # só GET
```

## Endereços do lab

Nenhum endereço real fica no código. Os padrões são fictícios (`10.20.0.0/24`), e o ambiente real é descrito no `.env`:

```dotenv
LAB_NETWORK=10.20.0.0/24          # também é o escopo padrão de SCAN_ALLOWED_NETWORKS
LAB_HOST_APPS=10.20.0.109         # host de aplicações (Docker)
LAB_HOST_SERVER2=10.20.0.90       # servidor de borda (Docker)
LAB_HOST_PROXMOX=10.20.0.103      # hipervisor
LAB_HOST_DESKTOP=10.20.0.104      # estação onde o núcleo roda
NODE_SSH_USERS=10.20.0.103=root,10.20.0.109=root
PAPERCLIP_URL=http://10.20.0.109:3100
PAPERCLIP_COMPANY_ID=
NINEROUTER_URL=http://10.20.0.90:20128/v1
TLS_CHECK_HOSTS=pass.homelab.example:443:Vaultwarden,10.20.0.109:8443:Wazuh Dashboard
```

Os testes fixam esses valores fictícios em `tests/conftest.py`, então o `.env` real nunca influencia a suíte.

## Domínio da máquina e da base de conhecimento

O prompt do agente descreve o ambiente em que ele roda: sistema operacional, usuário, pastas permitidas (`AGENT_FILE_ROOTS`), local do vault e formato das tarefas (`- [ ]`). Para perguntas sobre o vault, ele consulta o conteúdo real com `files.search` ou com `grep` no host `local`, em vez de se apoiar só na busca aproximada. As ferramentas de arquivo são só de leitura e recusam arquivos com cara de segredo, `.ssh`, `.gnupg` e `.git`. Comandos que alteram algo passam pela classificação de risco e pela confirmação do operador.

## Caminhos

- Dados: `$AGENT_ZERO_DATA_DIR` ou `~/.local/share/agent-zero` (`$XDG_DATA_HOME`), com permissão 700: banco, logs, backups, caixa de entrada do sentinela e capturas.
- `AGENT_FILE_ROOTS` é separado por `;`.
- Caminhos no formato do Windows (`C:\...`, `\\servidor`) são recusados no Linux, em vez de virarem nomes relativos.

## Limitações

- **Tela** (`core/media/desktop.py`): `mss` e `pyautogui` dependem do X11. Numa sessão Wayland, a ferramenta responde "indisponível" em vez de capturar a tela errada.
- **Ferramentas revisadas** (`core/toolbox/reviewed_tools.py`): no Linux usam `ip neigh`, `systemctl`, `journalctl` e o socket do Docker, e dependem das permissões do usuário.
- **Interface web:** a API escuta só em loopback. Expor a API para um painel em outra máquina exige um proxy reverso com HTTPS e autenticação, e é uma decisão de implantação.
- O `requirements/lock.txt` marca com `sys_platform == "linux"` os pacotes só do Linux (`SecretStorage`, `jeepney`, `cryptography`, `cffi`, `pycparser`, `python3-xlib`).
