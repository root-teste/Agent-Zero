# Inicia o Node Hub (os daemons az-node dos aparelhos conectam aqui). Porta 8078 na LAN/Tailscale.
# Autostart: crie um .vbs em shell:startup (salvo em UTF-16) rodando:
#   pythonw -m core.node_hub   com CurrentDirectory na raiz do projeto
$ErrorActionPreference = "Stop"
Set-Location (Resolve-Path "$PSScriptRoot\..\..")
Write-Host "Node Hub em http://0.0.0.0:$(if ($env:NODE_HUB_PORT) { $env:NODE_HUB_PORT } else { 8078 })" -ForegroundColor Cyan
& ".\.venv\Scripts\python.exe" -m core.node_hub
