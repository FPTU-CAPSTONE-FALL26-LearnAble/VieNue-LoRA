param(
    [Parameter(Mandatory = $true)][string]$ControllerPython,
    [Parameter(Mandatory = $true)][string]$RuntimePython,
    [Parameter(Mandatory = $true)][string]$InnoCompiler
)
$ErrorActionPreference = 'Stop'
$agentRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
Push-Location $agentRoot
try {
    # Environments must be prepared by the release engineer. This script never installs dependencies.
    & $ControllerPython -m PyInstaller --noconfirm packaging/controller.spec
    if ($LASTEXITCODE -ne 0) { throw 'Controller packaging failed' }
    & $RuntimePython -m PyInstaller --noconfirm packaging/runtime.spec
    if ($LASTEXITCODE -ne 0) { throw 'Runtime packaging failed' }
    & $InnoCompiler packaging/LearnAbleTTS.iss
    if ($LASTEXITCODE -ne 0) { throw 'Installer compilation failed' }
} finally {
    Pop-Location
}
