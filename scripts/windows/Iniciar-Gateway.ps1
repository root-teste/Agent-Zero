# Inicia o gateway do modelo local (API Chat Completions na frente do Ollama).
# Consumidor previsto: 9Router -> Paperclip (Custom model provider). Só texto, sem ferramentas.
# Exige MODEL_GATEWAY_KEY no .env. Fora do loopback, publique só atrás do NPM (HTTPS).
$ErrorActionPreference = "Stop"
Set-Location (Resolve-Path "$PSScriptRoot\..\..")

if (Test-Path ".env") {
  Get-Content ".env" | Where-Object { $_ -match "^\s*[^#].*=" } | ForEach-Object {
    $k, $v = $_ -split "=", 2
    [Environment]::SetEnvironmentVariable($k.Trim(), $v.Trim().Trim("'").Trim('"'), "Process")
  }
}

if (-not $env:MODEL_GATEWAY_HOST) { $env:MODEL_GATEWAY_HOST = "127.0.0.1" }
if (-not $env:MODEL_GATEWAY_PORT) { $env:MODEL_GATEWAY_PORT = "8079" }

& ".\.venv\Scripts\python.exe" -m core.model_gateway
