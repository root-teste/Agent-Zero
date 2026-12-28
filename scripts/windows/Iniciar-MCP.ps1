# Inicia o servidor MCP do Agente Zero (as "mãos" locais do Paperclip).
# Expõe network.inventory/route, brain.search, system.snapshot, pentest.scan via MCP HTTP.
# Produção: atrás do NPM (HTTPS/step-ca). Nunca exponha fora do loopback sem MCP_API_KEY.
$ErrorActionPreference = "Stop"
Set-Location (Resolve-Path "$PSScriptRoot\..\..")

# Carrega .env se existir (SECOND_BRAIN_ROOT, SYSTEM_API_KEY, MCP_*)
if (Test-Path ".env") {
  Get-Content ".env" | Where-Object { $_ -match "^\s*[^#].*=" } | ForEach-Object {
    $k, $v = $_ -split "=", 2
    [Environment]::SetEnvironmentVariable($k.Trim(), $v.Trim(), "Process")
  }
}

if (-not $env:MCP_HOST) { $env:MCP_HOST = "127.0.0.1" }
if (-not $env:MCP_PORT) { $env:MCP_PORT = "8077" }

Write-Host "MCP Agente Zero em http://$($env:MCP_HOST):$($env:MCP_PORT)/mcp" -ForegroundColor Cyan
& ".\.venv\Scripts\python.exe" -m core.mcp_server
