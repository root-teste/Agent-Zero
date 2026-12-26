# Sentinela do Agente Zero: espera arquivos na caixa de entrada e vigia os aparelhos do lab.
# Fica rodando nesta janela e imprime cada alerta. Com o `az chat` aberto, os alertas aparecem lá também.
#   $env:SENTINEL_LAB = "false"        -> só arquivos, sem vigiar os aparelhos
#   $env:SENTINEL_LAB_MINUTES = "15"   -> intervalo da vigília do lab
$ErrorActionPreference = "Stop"
Set-Location (Resolve-Path "$PSScriptRoot\..\..")
& ".\.venv\Scripts\python.exe" -m core.sentinel
