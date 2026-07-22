$ErrorActionPreference = "Stop"

$ProjectRoot = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
$LauncherScript = Join-Path $PSScriptRoot "launcher.py"
$BuildRoot = Join-Path $PSScriptRoot "build"
$DistRoot = Join-Path $PSScriptRoot "dist"
$SpecRoot = $PSScriptRoot
$OutputExe = Join-Path $ProjectRoot "CarCalibrationAI.exe"

if (-not (Test-Path $Python)) {
    throw "Virtual environment Python not found: $Python"
}

if (-not (Test-Path $LauncherScript)) {
    throw "Launcher script not found: $LauncherScript"
}

Write-Host "Installing/updating PyInstaller..."
& $Python -m pip install --upgrade pyinstaller

Write-Host "Removing previous launcher build..."
Remove-Item $BuildRoot -Recurse -Force -ErrorAction SilentlyContinue
Remove-Item $DistRoot -Recurse -Force -ErrorAction SilentlyContinue
Remove-Item (Join-Path $SpecRoot "CarCalibrationAI.spec") -Force -ErrorAction SilentlyContinue

Write-Host "Building CarCalibrationAI.exe..."
& $Python -m PyInstaller `
    --noconfirm `
    --clean `
    --onefile `
    --noconsole `
    --name "CarCalibrationAI" `
    --distpath $DistRoot `
    --workpath $BuildRoot `
    --specpath $SpecRoot `
    $LauncherScript

$BuiltExe = Join-Path $DistRoot "CarCalibrationAI.exe"

if (-not (Test-Path $BuiltExe)) {
    throw "PyInstaller completed but the EXE was not found: $BuiltExe"
}

Copy-Item $BuiltExe $OutputExe -Force

Write-Host ""
Write-Host "Launcher created successfully:"
Write-Host $OutputExe
Write-Host ""
Write-Host "Double-click CarCalibrationAI.exe to start the workbench."
