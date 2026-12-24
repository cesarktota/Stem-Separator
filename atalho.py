# -*- coding: utf-8 -*-
"""
Cria o atalho "Stem Separator" na Área de Trabalho do Windows.

Módulo independente (não importa customtkinter/pygame), então pode ser
usado pelo instalar.bat e pelo app.

Uso:  python atalho.py        -> cria (ou recria) o atalho
      from atalho import criar
"""
import os
import subprocess
import sys

NOME_ATALHO = "Stem Separator"


def _base_projeto() -> str:
    return os.path.dirname(os.path.abspath(__file__))


def gerar_icone(caminho: str):
    """Gera um ícone .ico simples (forminha de onda) com Pillow, se possível."""
    if os.path.exists(caminho):
        return caminho
    try:
        from PIL import Image, ImageDraw
    except Exception:
        return None
    tam = 256
    img = Image.new("RGBA", (tam, tam), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    # fundo escuro arredondado
    d.rounded_rectangle([8, 8, tam - 8, tam - 8], radius=56,
                        fill=(24, 26, 32, 255), outline=(59, 142, 208, 255), width=8)
    # barras de "waveform"
    alturas = [60, 110, 170, 90, 140, 70]
    cores = [(59, 142, 208), (79, 191, 168), (245, 166, 35)]
    bw = 22
    gap = 14
    total = len(alturas) * bw + (len(alturas) - 1) * gap
    x0 = (tam - total) // 2
    meio = tam // 2
    for i, (alt, cor) in enumerate(zip(alturas, cores * 3)):
        x = x0 + i * (bw + gap)
        d.rounded_rectangle([x, meio - alt // 2, x + bw, meio + alt // 2],
                            radius=8, fill=cor + (255,))
    try:
        img.save(caminho, sizes=[(16, 16), (24, 24), (32, 32), (48, 48),
                                 (64, 64), (128, 128), (256, 256)])
        return caminho
    except Exception:
        return None


def criar():
    """Cria o atalho .lnk na Área de Trabalho e retorna o caminho."""
    base = _base_projeto()
    app_py = os.path.join(base, "app.py")
    pythonw = os.path.join(base, ".venv", "Scripts", "pythonw.exe")
    alvo = pythonw if os.path.exists(pythonw) else sys.executable
    ico = gerar_icone(os.path.join(base, "icone.ico"))

    script = f"""
    $ws = New-Object -ComObject WScript.Shell
    $desktop = [Environment]::GetFolderPath('Desktop')
    $lnk = $ws.CreateShortcut("$desktop\\{NOME_ATALHO}.lnk")
    $lnk.TargetPath = '{alvo}'
    $lnk.Arguments = '\"{app_py}\"'
    $lnk.WorkingDirectory = '{base}'
    """
    if ico:
        script += f"    $lnk.IconLocation = '{ico},0'\n"
    script += f"""
    $lnk.Description = '{NOME_ATALHO} — separador de instrumentos (stems)'
    $lnk.Save()
    """
    subprocess.run(["powershell", "-NoProfile", "-Command", script], check=True)
    return os.path.join(os.environ.get("USERPROFILE", ""), "Desktop", f"{NOME_ATALHO}.lnk")


if __name__ == "__main__":
    caminho = criar()
    print(f"[OK] Atalho criado: {caminho}")