#!/usr/bin/env bash
# Inicialização automática no Linux com unidades systemd --user (equivalente a Instalar-Autostart.ps1).
# VOCÊ roda este script; o assistente não instala inicialização automática por conta própria.
# Nada roda como root. As unidades ficam em ~/.config/systemd/user/agent-zero-*.service.
#
#   ./scripts/linux/instalar-autostart.sh --mostrar                 mostra as unidades, sem gravar nada
#   ./scripts/linux/instalar-autostart.sh                           grava as unidades (api, sentinela)
#   ./scripts/linux/instalar-autostart.sh --ativar                  grava, habilita no login e inicia agora
#   ./scripts/linux/instalar-autostart.sh --somente api,nodehub     escolhe quais (api, sentinela, nodehub)
#   ./scripts/linux/instalar-autostart.sh --remover                 para, desabilita e apaga as unidades
#
# A API sobe só em 127.0.0.1:8000. O Node Hub escuta na LAN (0.0.0.0:8078) e por isso fica fora do padrão.
# A API pede o ollama.service (Wants/After); a unidade do Ollama é instalada à parte (docs/LINUX.md).
set -euo pipefail
root="$(cd "$(dirname "$(readlink -f "$0")")/../.." && pwd)"
python="$root/.venv/bin/python"
units="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
mode=gravar
ativar=false
somente="api,sentinela"

while [ $# -gt 0 ]; do
    case "$1" in
        --mostrar) mode=mostrar ;;
        --remover) mode=remover ;;
        --ativar) ativar=true ;;
        --somente) somente="${2:?informe a lista}"; shift ;;
        *) echo "Opção desconhecida: $1" >&2; exit 2 ;;
    esac
    shift
done

[ -x "$python" ] || { echo "Ambiente Python ausente. Consulte README.md (Linux)." >&2; exit 1; }

# systemd aceita espaços: entre aspas em ExecStart, direto em WorkingDirectory.
unit() { # nome descrição comando [pré-comando] [unidade de que depende]
    cat <<EOF
[Unit]
Description=$2
After=network-online.target${5:+ $5}
${5:+Wants=$5
}
[Service]
Type=simple
WorkingDirectory=$root
${4:+ExecStartPre=$4
}ExecStart=$3
Restart=on-failure
RestartSec=10
UMask=0077
NoNewPrivileges=yes
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=default.target
EOF
}

render() {
    case "$1" in
        api) unit api "Agente Zero - API local (127.0.0.1:8000)" \
                "\"$python\" -m uvicorn core.main:app --host 127.0.0.1 --port 8000 --no-access-log" \
                "\"$python\" -c \"from core.config import settings; settings.validate(); from core.ops import maintenance_restore; maintenance_restore.apply_pending()\"" \
                "ollama.service" ;;
        sentinela) unit sentinela "Agente Zero - Sentinela" "\"$python\" -m core.sentinel" ;;
        nodehub) unit nodehub "Agente Zero - Node Hub (LAN 8078)" "\"$python\" -m core.node_hub" ;;
        *) echo "Serviço desconhecido: $1 (use api, sentinela, nodehub)" >&2; exit 2 ;;
    esac
}

IFS=, read -r -a nomes <<< "$somente"
for nome in "${nomes[@]}"; do
    alvo="$units/agent-zero-$nome.service"
    case "$mode" in
        mostrar) echo "# $alvo"; render "$nome"; echo ;;
        remover)
            systemctl --user disable --now "agent-zero-$nome.service" 2>/dev/null || true
            rm -f -- "$alvo" && echo "Removido: $nome" ;;
        gravar)
            mkdir -p "$units"
            render "$nome" > "$alvo"
            echo "Gravado: $alvo" ;;
    esac
done

[ "$mode" = mostrar ] && exit 0
systemctl --user daemon-reload
if [ "$mode" = gravar ]; then
    if $ativar; then
        for nome in "${nomes[@]}"; do systemctl --user enable --now "agent-zero-$nome.service"; done
        echo "Ativo agora e a cada login. Estado: systemctl --user status 'agent-zero-*'"
    else
        echo "Para ligar: systemctl --user enable --now agent-zero-<nome>.service (ou rode com --ativar)."
    fi
    echo "Não use iniciar.sh junto com a unidade api: os dois disputam a porta 8000."
fi
