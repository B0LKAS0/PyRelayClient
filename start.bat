@echo off
title RotMG Player - Python GUI
cd /d "%~dp0"

echo Starting RotMG Player (pyrelay + DearPyGui)...
echo.

python gui.py
if errorlevel 1 (
    echo.
    echo Failed to start. Make sure:
    echo   - Python 3 is installed and on PATH
    echo   - Dependencies are installed: cd backend\pyrelay-master ^&^& pip install -r requirements.txt
    echo   - Accounts.json exists in backend\pyrelay-master
    echo.
)

pause
