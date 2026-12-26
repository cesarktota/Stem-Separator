# -*- coding: utf-8 -*-
"""Debug 15h: reprod o fluxo real (abrir mp3 c/ capa => separacao) e inspeciona
empilhamento/geomtria entre a label da capa e as linhas dos stems."""
import os, sys, time, io, struct
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import app as appmod

# --- gera mp3 fake com capa ---
from PIL import Image
img = Image.new("RGB", (300, 300), (30, 120, 200))
buf = io.BytesIO(); img.save(buf, format="PNG"); png = buf.getvalue()
def synchsafe(n):
    return bytes([(n >> 21) & 0x7F, (n >> 14) & 0x7F, (n >> 7) & 0x7F, n & 0x7F])
apic = bytes([0]) + b"image/png\x00" + bytes([3]) + b"\x00" + png
frame = b"APIC" + struct.pack(">I", len(apic)) + bytes([0, 0]) + apic
header = b"ID3" + bytes([3, 0, 0]) + synchsafe(len(frame))
caminho_mp3 = "C:/tmp/bpm_com_capa.mp3"

import tkinter.filedialog
tkinter.filedialog.askopenfilename = lambda **kw: caminho_mp3

a = appmod.App()
a.geometry("1400x900")

def info(tag):
    fs = a.frame_stems
    lbl = a._capa_lbl
    print(f"[{tag}] frame_stems {fs.winfo_width()}x{fs.winfo_height()} | "
          f"capa_lbl={'None' if lbl is None else f'{lbl.winfo_width()}x{lbl.winfo_height()}'} | "
          f"stems={len(a.stems)} | children={len(fs.winfo_children())}")
    # ordem dos filhos (empilhamento: ltimo criado fica por cima)
    for i, c in enumerate(fs.winfo_children()):
        try:
            print(f"   filho[{i}]: {c.__class__.__name__} mapped={c.winfo_ismapped()} "
                  f"{c.winfo_width()}x{c.winfo_height()} y={c.winfo_y()}")
        except Exception as e:
            print(f"   filho[{i}]: ERRO {e}")

def rodar():
    a._escolher_arquivo()
    for _ in range(200):  # espera separao terminar
        a.update(); time.sleep(0.05)
        if a.stems:
            break
    time.sleep(1.0)
    for _ in range(20):
        a.update(); time.sleep(0.05)
    info("ps-abrir")
    # redimensiona a janela e v锚 mais tarde
    a.geometry("900x600")
    for _ in range(30):
        a.update(); time.sleep(0.05)
    time.sleep(0.6)
    for _ in range(10):
        a.update(); time.sleep(0.05)
    info("ps-resize")
    a.after(200, a.destroy)

a.after(400, rodar)
a.mainloop()