#!/usr/bin/env bash
# Node Hub (daemons dos aparelhos). Atenção: o padrão é 0.0.0.0:8078 (LAN); defina NODE_HUB_HOST=127.0.0.1 se não usar.
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")/../.."
python=.venv/bin/python
[ -x "$python" ] || { echo "Ambiente Python ausente. Consulte README.md (Linux) para preparar o projeto." >&2; exit 1; }
exec "$python" -m core.node_hub
