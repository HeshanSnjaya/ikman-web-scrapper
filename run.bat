@echo off
REM One-click launcher: creates a virtual environment on first run, installs/updates dependencies
REM when requirements.txt changes, starts the web UI at http://127.0.0.1:5000 and opens it.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Creating virtual environment...
    python -m venv .venv || goto :error
)
fc /b requirements.txt .venv\requirements.installed >nul 2>&1
if errorlevel 1 (
    echo Installing dependencies...
    ".venv\Scripts\python.exe" -m pip install --upgrade pip >nul
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto :error
    copy /y requirements.txt .venv\requirements.installed >nul
)
".venv\Scripts\python.exe" app.py %*
goto :eof

:error
echo.
echo Setup failed. Make sure Python 3.9+ is installed and on PATH.
pause
