@echo off
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo Please run start.bat at least once first, to set up the app.
    pause
    exit /b 1
)

".venv\Scripts\python.exe" backup.py restore

pause
