@echo off
chcp 65001 >nul
title Stem Separator — Instalador
cd /d "%~dp0"

echo ============================================
echo  Stem Separator — Instalacao (primeira vez)
echo ============================================
echo.

where python >nul 2>nul
if errorlevel 1 (
    echo [ERRO] Python nao encontrado. Instale Python 3.10+ em python.org
    echo        e marque a opcao "Add Python to PATH" na instalacao.
    pause
    exit /b 1
)

if not exist .venv (
    echo Criando ambiente virtual...
    python -m venv .venv
    if errorlevel 1 (
        echo [ERRO] Falha ao criar o ambiente virtual.
        pause
        exit /b 1
    )
)

echo Instalando dependencias (pode demorar — baixa o PyTorch, ~2 GB)...
call .venv\Scripts\activate.bat
if exist .venv\Scripts\pip.exe (
    python -m pip install --upgrade pip >nul
    python -m pip install -r requirements.txt
) else (
    where uv >nul 2>nul
    if errorlevel 1 (
        echo [ERRO] Ambiente sem pip e sem uv. Recrie com: python -m venv .venv --clear
        pause
        exit /b 1
    )
    uv pip install --python .venv -r requirements.txt
)
if errorlevel 1 (
    echo [ERRO] Falha na instalacao das dependencias.
    pause
    exit /b 1
)

echo.
echo [OK] Instalacao concluida!
echo Criando atalho na Area de Trabalho...
.venv\Scripts\python.exe atalho.py
if errorlevel 1 (
    echo [AVISO] Nao foi possivel criar o atalho automaticamente.
    echo         Use o botao "Criar atalho na Area de Trabalho" dentro do app.
)
echo.
echo Use "executar.bat" ou o atalho "Stem Separator" na Area de Trabalho.
pause