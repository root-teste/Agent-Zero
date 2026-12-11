$ErrorActionPreference = 'Stop'
$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
Push-Location -LiteralPath $PSScriptRoot
try {
    $runtimeDirectory = & $python -c "from core.config import settings; from core.runtime_paths import data_directory; print(data_directory())"
    if ($LASTEXITCODE -ne 0) { throw 'Não foi possível localizar o registo da aplicação.' }
    $basePython = & $python -c "import sys; print(sys._base_executable)"
    if ($LASTEXITCODE -ne 0) { throw 'Não foi possível verificar o runtime da aplicação.' }
} finally { Pop-Location }
$stateFile = Join-Path $runtimeDirectory 'run-state.json'
if (!(Test-Path -LiteralPath $stateFile)) { Write-Output 'Nenhum arranque registado.'; exit 0 }
$state = Get-Content -Raw -LiteralPath $stateFile | ConvertFrom-Json
$project = [IO.Path]::GetFullPath($PSScriptRoot)
if ([IO.Path]::GetFullPath($state.project) -ne $project) { throw 'O registo pertence a outro projeto; nenhum processo foi alterado.' }
$expectedPython = Join-Path $project '.venv\Scripts\python.exe'
$stopTargets = @()
foreach ($serviceId in $state.pids) {
    $service = Get-CimInstance Win32_Process -Filter "ProcessId = $([int]$serviceId)"
    if (!$service) { continue }
    if ($service.ExecutablePath -ne $expectedPython -or $service.CommandLine -notmatch '-m (uvicorn core\.main:app)') {
        throw "O processo $serviceId não corresponde ao serviço esperado; foi preservado."
    }
    # O Python da venv no Windows mantém um processo-filho com o runtime base.
    # Validar toda a lista antes de parar qualquer processo; não deixar a porta aberta.
    $component = [regex]::Match($service.CommandLine, '-m (uvicorn core\.main:app)').Value
    foreach ($child in @(Get-CimInstance Win32_Process -Filter "ParentProcessId = $([int]$serviceId)")) {
        if ($child.ExecutablePath -eq (Join-Path $env:SystemRoot 'System32\conhost.exe') -and
            $child.CommandLine -match 'conhost\.exe 0x[0-9a-f]+$') { continue }
        if ($child.ExecutablePath -ne $basePython -or $child.CommandLine -notmatch [regex]::Escape($component)) {
            throw 'Um processo-filho não corresponde à aplicação; nenhum processo foi parado.'
        }
        $stopTargets += $child
    }
    $stopTargets += $service
}
foreach ($target in $stopTargets) {
    $current = Get-CimInstance Win32_Process -Filter "ProcessId = $([int]$target.ProcessId)"
    if (!$current) { continue }
    if ($current.CreationDate -ne $target.CreationDate) { throw 'O processo mudou desde a verificação; foi preservado.' }
    Stop-Process -Id ([int]$target.ProcessId) -Force
}
Remove-Item -LiteralPath $stateFile
Write-Output 'Serviços locais do Agente Zero parados.'
