@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo CS Firsat Radari baslatiliyor (http://127.0.0.1:8000)...
python main.py serve --port 8000 --open
if errorlevel 1 (
    echo.
    echo Uygulama beklenmedik sekilde durdu. Python 3.11+ kurulu oldugundan emin olun.
    pause
)
