@echo off
setlocal
cd /d "%~dp0"

cscript //nologo create_shortcut.vbs "%~dp0"

echo.
echo Done. A "Calendar" shortcut has been created on your Desktop.
echo Next time you can start the app with a single double-click on it.
echo.
pause
