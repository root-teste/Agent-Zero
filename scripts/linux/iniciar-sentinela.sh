#!/usr/bin/env bash
# Sentinela: caixa de entrada e vigília do lab (SENTINEL_LAB=false para só arquivos).
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")/../.."
python=.venv/bin/python
[ -x "$python" ] || { echo "Ambiente Python ausente. Consulte README.md (Linux) para preparar o projeto." >&2; exit 1; }
exec "$python" -m core.sentinel
