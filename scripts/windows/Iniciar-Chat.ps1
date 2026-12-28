# Abre a conversa contínua com o Agente Zero (az chat). Ao sair, oferece compactar na memória.
$ErrorActionPreference = "Stop"
Set-Location (Resolve-Path "$PSScriptRoot\..\..")
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$env:PYTHONIOENCODING = "utf-8"
& ".\.venv\Scripts\python.exe" -m cli.chat
