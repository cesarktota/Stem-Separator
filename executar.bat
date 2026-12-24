@echo off
chcp 65001 >nul
title Stem Separator
cd /d "%~dp0"

if not exist .venv (
    echo Ambiente ainda nao instalado. Execute primeiro: instalar.bat
    pause
    exit /b 1
)

call .venv\Scripts\activate.bat
python app.py
if errorlevel 1 pause