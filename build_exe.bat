@echo off
chcp 65001 >nul
title Stem Separator — Gerar Executavel (CPU, arquivo unico)
cd /d "%~dp0"

echo ============================================
echo  Gerando dist\StemSeparator.exe (CPU-only)
echo ============================================
echo.
echo Este build usa PyTorch SEM CUDA: roda em qualquer
echo Windows 10/11 (sem GPU, GPU AMD ou NVIDIA via CPU).
echo.

if not exist .venv_cpu (
    echo Criando ambiente de build .venv_cpu...
    uv venv .venv_cpu --python 3.13
    if errorlevel 1 (
        echo [ERRO] uv nao encontrado. Instale em https://docs.astral.sh/uv/
        pause
        exit /b 1
    )
)

echo Instalando dependencias de build (CPU)...
uv pip install --python .venv_cpu torch torchaudio --index-url https://download.pytorch.org/whl/cpu
uv pip install --python .venv_cpu demucs customtkinter pygame numpy pillow lameenc pyinstaller
if errorlevel 1 (
    echo [ERRO] Falha ao instalar dependencias.
    pause
    exit /b 1
)

echo Baixando UPX (compressor de DLLs/exe)...
if not exist _upx\upx.exe (
    mkdir _upx 2>nul
    curl -sL -o _upx\upx.zip https://github.com/upx/upx/releases/download/v4.2.4/upx-4.2.4-win64.zip
    if errorlevel 1 (
        echo [AVISO] Falha ao baixar UPX; build sem compressao UPX.
    ) else (
        tar -xf _upx\upx.zip -C _upx --strip-components=1 upx-4.2.4-win64/upx.exe 2>nul
        if errorlevel 1 unzip -o -q _upx\upx.zip -d _upx 2>nul
    )
)
set UPXDIR=
if exist _upx\upx.exe (
    rem Comprime APENAS torch_cpu.dll manualmente (UPX do PyInstaller quebra
    rem o carregamento das DLLs do torch no exe - testado).
    if not exist _upx\torch_cpu_packed.dll (
        _upx\upx.exe --best -o _upx\torch_cpu_packed.dll .venv_cpu\Lib\site-packages\torch\lib\torch_cpu.dll
    )
    if exist _upx\torch_cpu_packed.dll (
        copy /y _upx\torch_cpu_packed.dll .venv_cpu\Lib\site-packages\torch\lib\torch_cpu.dll >nul
    )
)

echo Compilando com PyInstaller (pode levar alguns minutos)...
.venv_cpu\Scripts\pyinstaller.exe --noconfirm --onefile --windowed ^
    --name "StemSeparator" --icon icone.ico --add-data "icone.ico;." --add-data "pesos;pesos" ^
    --collect-all customtkinter --collect-all pygame --collect-all demucs ^
    --collect-all torchaudio --collect-all dora_search --collect-all julius ^
    --collect-all openunmix --collect-all einops --collect-all soundfile ^
    --hidden-import numpy.core.multiarray --hidden-import numpy._core ^
    --collect-submodules numpy ^
    --exclude-module torch._inductor --exclude-module torch._dynamo ^
    --exclude-module huggingface_hub --exclude-module hf_xet ^
    --exclude-module sympy --exclude-module networkx ^
    --exclude-module pydoc --exclude-module tkinter.test --exclude-module lib2to3 ^
    --exclude-module numpy.tests --exclude-module pygame.examples --exclude-module pygame.pkgconfig ^
    --exclude-module matplotlib --exclude-module scipy ^
    --exclude-module pandas --exclude-module IPython ^
    app.py
if errorlevel 1 (
    echo [ERRO] Falha na compilacao.
    pause
    exit /b 1
)

echo.
echo [OK] Executavel gerado: dist\StemSeparator.exe
echo.
echo Observacoes:
echo  - Os pesos dos modelos HTDemucs e HTDemucs 6S ja vao embutidos
echo    no executavel (~139 MB extras): roda sem internet.
echo  - Os modelos MDX e MDX Extra (~1,3 GB) nao vao embutidos para
echo    manter o exe pequeno; se selecionados em PC sem internet,
echo    o app mostrara erro de rede.
echo  - Cada abertura extrai os arquivos para %TEMP% (pode demorar
echo    alguns segundos na primeira vez).
pause