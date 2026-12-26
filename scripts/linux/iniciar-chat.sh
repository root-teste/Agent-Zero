#!/usr/bin/env bash
# Abre a conversa contínua com o Agente Zero (az chat).
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")/../.."
python=.venv/bin/python
[ -x "$python" ] || { echo "Ambiente Python ausente. Consulte README.md (Linux) para preparar o projeto." >&2; exit 1; }
export PYTHONIOENCODING=utf-8
exec "$python" -m cli.chat
