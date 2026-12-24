# -*- coding: utf-8 -*-
"""Baixa os pesos dos modelos HTDemucs e HTDemucs 6S para a pasta pesos/.

Os arquivos .th não vão no repositório git (são ~139 MB no total).
Rode este script uma vez após clonar:

    python baixar_pesos.py

Ele salva em pesos/hub/checkpoints/ com os nomes exatos que o
torch.hub espera. O app/app.py detecta essa pasta automaticamente.
"""
import os
import sys
import urllib.request

BASE = os.path.dirname(os.path.abspath(__file__))
DEST = os.path.join(BASE, "pesos", "hub", "checkpoints")
ROOT = "https://dl.fbaipublicfiles.com/demucs/hybrid_transformer/"
ARQUIVOS = ["955717e8-8726e21a.th", "5c90dfd2-34c22ccb.th"]


def baixar(nome):
    url = ROOT + nome
    destino = os.path.join(DEST, nome)
    if os.path.exists(destino):
        print(f"[OK] já existe: {nome}")
        return
    print(f"[...] baixando {nome} ...")
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=60) as r, open(destino, "wb") as f:
        total = int(r.headers.get("Content-Length", 0))
        lido = 0
        while True:
            buf = r.read(1024 * 256)
            if not buf:
                break
            f.write(buf)
            lido += len(buf)
            if total:
                print(f"\r    {lido * 100 // total}%", end="", flush=True)
    print(f"\n[OK] {nome} pronto")


if __name__ == "__main__":
    os.makedirs(DEST, exist_ok=True)
    try:
        for nome in ARQUIVOS:
            baixar(nome)
        print("\nTudo pronto! O app já usará esses pesos (modo offline).")
    except Exception as e:
        print(f"\n[ERRO] {e}", file=sys.stderr)
        sys.exit(1)
