#!/usr/bin/env bash
# Servidor MCP do Agente Zero. Padrão 127.0.0.1:8077; fora do loopback só com MCP_API_KEY e atrás do NPM.
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")/../.."
python=.venv/bin/python
[ -x "$python" ] || { echo "Ambiente Python ausente. Consulte README.md (Linux) para preparar o projeto." >&2; exit 1; }
exec "$python" -m core.mcp_server
