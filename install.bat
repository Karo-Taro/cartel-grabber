@echo off
chcp 65001 >nul
title Cartel Grabber - установка
cd /d "%~dp0"

echo === Создаю venv ===
python -m venv venv
if errorlevel 1 (
    echo Не нашёл python. Поставь Python 3.10+ и добавь в PATH.
    pause
    exit /b 1
)

echo.
echo === Ставлю зависимости ===
venv\Scripts\python.exe -m pip install --upgrade pip
venv\Scripts\python.exe -m pip install -r requirements.txt

echo.
echo === Проверка окружения ===
venv\Scripts\python.exe -m cartel_grabber doctor

echo.
echo Готово. Запуск: start.bat
pause
