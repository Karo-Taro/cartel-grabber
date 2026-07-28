@echo off
chcp 65001 >nul
title Cartel Grabber
cd /d "%~dp0"

if exist "venv\Scripts\pythonw.exe" (
    start "" "venv\Scripts\pythonw.exe" -m cartel_grabber gui
    exit /b 0
)

python -c "import PySide6" 2>nul
if errorlevel 1 (
    echo Не вижу зависимостей. Запусти install.bat
    pause
    exit /b 1
)

start "" pythonw -m cartel_grabber gui
