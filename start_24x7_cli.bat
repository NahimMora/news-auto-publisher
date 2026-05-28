@echo off
setlocal
cd /d "%~dp0"

title HolaSalta 24x7 CLI

set "PYTHON_CMD="

if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -V >nul 2>&1
    if not errorlevel 1 set "PYTHON_CMD=.venv\Scripts\python.exe"
)

if not defined PYTHON_CMD (
    py -3 -V >nul 2>&1
    if not errorlevel 1 set "PYTHON_CMD=py -3"
)

if not defined PYTHON_CMD (
    python -V >nul 2>&1
    if not errorlevel 1 set "PYTHON_CMD=python"
)

if not defined PYTHON_CMD (
    echo No se encontro un Python funcional para iniciar el supervisor.
    pause
    exit /b 1
)

echo Iniciando supervisor 24/7...
call %PYTHON_CMD% -u run_24x7.py
echo.
echo Supervisor finalizado.
pause
