#!/usr/bin/env bash
# Para os serviços iniciados por iniciar.sh, validando cada processo (equivalente a Parar.ps1).
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
python=.venv/bin/python
[ -x "$python" ] || { echo "Ambiente Python ausente. Consulte README.md (Linux) para preparar o projeto." >&2; exit 1; }
exec "$python" -m core.stop
