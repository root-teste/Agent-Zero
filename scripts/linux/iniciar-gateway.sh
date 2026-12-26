#!/usr/bin/env bash
# Gateway do modelo local (Chat Completions na frente do Ollama). Padrão 127.0.0.1:8079; exige MODEL_GATEWAY_KEY.
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")/../.."
python=.venv/bin/python
[ -x "$python" ] || { echo "Ambiente Python ausente. Consulte README.md (Linux) para preparar o projeto." >&2; exit 1; }
exec "$python" -m core.model_gateway
