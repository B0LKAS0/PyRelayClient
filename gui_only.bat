@echo off
setlocal
title RotMG Player - GUI Only

cd /d "%~dp0"

REM GUI-only dev launcher (no pyrelay clients)
python gui_only.py

echo.
echo [GUI ONLY] Exited. Press any key to close...
pause >nul

