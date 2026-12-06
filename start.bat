@echo off
setlocal
cd /d "%~dp0"

set "PYCMD="

where python >nul 2>nul
if not errorlevel 1 set "PYCMD=python"

if defined PYCMD goto havepython
where py >nul 2>nul
if not errorlevel 1 set "PYCMD=py -3"

:havepython
if not defined PYCMD goto nopython

if exist ".venv\Scripts\pythonw.exe" goto setupdone

echo First-time setup, please wait a minute...
%PYCMD% -m venv .venv
if errorlevel 1 goto novenv

:setupdone
echo Checking required components...
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q --upgrade pip
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r requirements.txt
if errorlevel 1 goto pipfail

echo.
echo Starting the calendar in the background. Look for its icon in the
echo system tray near the clock. This window will close automatically.
echo.

start "" ".venv\Scripts\pythonw.exe" app.py
timeout /t 2 /nobreak >nul
exit /b 0

:nopython
echo.
echo Python was not found on this computer.
echo.
echo What to do:
echo   1. Open https://www.python.org/downloads/
echo   2. Download and install Python 3.10 or newer
echo   3. During installation, check the box "Add python.exe to PATH"
echo   4. Run start.bat again after installing
echo.
pause
exit /b 1

:novenv
echo.
echo Could not create the Python environment.
echo Please make sure Python is installed correctly and try again.
echo.
pause
exit /b 1

:pipfail
echo.
echo Could not install required components.
echo Please check your internet connection ^(needed only for this first setup^) and try again.
echo.
pause
exit /b 1
