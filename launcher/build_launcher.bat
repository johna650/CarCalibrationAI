@echo off
setlocal

cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0build_launcher.ps1"

if errorlevel 1 (
    echo.
    echo Launcher build failed.
    pause
    exit /b 1
)

echo.
echo Launcher build completed.
pause
