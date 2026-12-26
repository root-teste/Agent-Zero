# Faz o Ollama, o Node Hub e o Sentinela iniciarem junto com o Windows (sem janela).
# VOCÊ roda este script — o assistente não instala inicialização automática por conta própria.
#
#   .\scripts\windows\Instalar-Autostart.ps1                 instala os três
#   .\scripts\windows\Instalar-Autostart.ps1 -Remover        desfaz
#   .\scripts\windows\Instalar-Autostart.ps1 -Somente Ollama,Sentinela
#
# Cria arquivos .vbs em shell:startup (UTF-16, como o do MCP). Nada roda como administrador.
param(
    [switch]$Remover,
    [ValidateSet("Ollama", "NodeHub", "Sentinela")] [string[]]$Somente = @("Ollama", "NodeHub", "Sentinela")
)
$ErrorActionPreference = "Stop"
$root = (Resolve-Path "$PSScriptRoot\..\..").Path
$startup = [Environment]::GetFolderPath("Startup")
$pythonw = Join-Path $root ".venv\Scripts\pythonw.exe"
$ollama = (Get-Command ollama -ErrorAction SilentlyContinue).Source

$items = @{
    "Ollama"    = @{ File = "AgenteZero-Ollama.vbs";    Dir = $root; Cmd = if ($ollama) { "`"$ollama`" serve" } else { $null } }
    "NodeHub"   = @{ File = "AgenteZero-NodeHub.vbs";   Dir = $root; Cmd = "`"$pythonw`" -m core.node_hub" }
    "Sentinela" = @{ File = "AgenteZero-Sentinela.vbs"; Dir = $root; Cmd = "`"$pythonw`" -m core.sentinel" }
}

foreach ($name in $Somente) {
    $item = $items[$name]
    $path = Join-Path $startup $item.File
    if ($Remover) {
        if (Test-Path $path) { Remove-Item $path -Confirm:$false; Write-Host "Removido: $name" -ForegroundColor Yellow }
        continue
    }
    if (-not $item.Cmd) { Write-Host "$name: executável não encontrado; pulei." -ForegroundColor Red; continue }
    $cmd = $item.Cmd.Replace('"', '""')
    $vbs = "Set sh = CreateObject(""WScript.Shell"")`r`nsh.CurrentDirectory = ""$($item.Dir)""`r`nsh.Run ""$cmd"", 0, False`r`n"
    [System.IO.File]::WriteAllText($path, $vbs, [System.Text.Encoding]::Unicode)   # UTF-16: o caminho tem acentos
    Write-Host "Instalado: $name -> $path" -ForegroundColor Green
}
if (-not $Remover) {
    Write-Host "`nPassa a valer no próximo login. Para ligar agora sem reiniciar:" -ForegroundColor Cyan
    Write-Host "  wscript `"$startup\AgenteZero-Ollama.vbs`"   (e os outros dois)"
    Write-Host "Confira depois com /diagnostico no az chat."
}
