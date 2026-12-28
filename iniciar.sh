#!/usr/bin/env bash
# Inicia a API do Agente Zero em 127.0.0.1:8000 (equivalente a Iniciar.ps1).
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
python=.venv/bin/python
[ -x "$python" ] || { echo "Ambiente Python ausente. Consulte README.md (Linux) para preparar o projeto." >&2; exit 1; }
exec "$python" -m core.launch
