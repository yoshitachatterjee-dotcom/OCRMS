$ErrorActionPreference = "Stop"

$ProjectRoot = Split-Path -Parent $PSScriptRoot
$PythonExe = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $PythonExe)) {
    $PythonExe = "python"
}

Write-Host "Building ClassFlow.exe using $PythonExe..."
Push-Location $ProjectRoot
try {
    & $PythonExe -m PyInstaller --noconfirm --clean "packaging\classflow.spec"
    $ExePath = Join-Path $ProjectRoot "dist\ClassFlow.exe"
    if (Test-Path $ExePath) {
        Write-Host "Build succeeded: $ExePath"
    } else {
        throw "Build completed but EXE was not found at $ExePath"
    }
} finally {
    Pop-Location
}
