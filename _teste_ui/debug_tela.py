# -*- coding: utf-8 -*-
"""Abre o app com mp3 c/ capa, espera separacao e captura a tela do app."""
import os, sys, time, io, struct
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import app as appmod
from PIL import Image
import tkinter.filedialog

apic_png = None
# gera mp3 fake com capa se nao existir
if not os.path.exists("C:/tmp/bpm_com_capa.mp3"):
    img = Image.new("RGB", (300, 300), (200, 60, 60))
    buf = io.BytesIO(); img.save(buf, format="PNG"); png = buf.getvalue()
    def synchsafe(n): return bytes([(n>>21)&0x7F,(n>>14)&0x7F,(n>>7)&0x7F,n&0x7F])
    apic = bytes([0]) + b"image/png\x00" + bytes([3]) + b"\x00" + png
    frame = b"APIC" + struct.pack(">I", len(apic)) + bytes([0,0]) + apic
    header = b"ID3" + bytes([3,0,0]) + synchsafe(len(frame))
    with open("C:/tmp/bpm_com_capa.mp3","wb") as f: f.write(header + open("C:/tmp/bpm.mp3","rb").read())

tkinter.filedialog.askopenfilename = lambda **kw: "C:/tmp/bpm_com_capa.mp3"

a = appmod.App()
a.geometry("1400x900")

def shot(tag):
    a.update_idletasks(); a.update()
    time.sleep(0.3)
    a.update()
    x, y = a.winfo_rootx(), a.winfo_rooty()
    w, h = a.winfo_width(), a.winfo_height()
    import pyautogui_stub
def rodar():
    a._escolher_arquivo()
    for _ in range(300):
        a.update(); time.sleep(0.05)
        if a.stems: break
    time.sleep(1.5)
    for _ in range(30): a.update(); time.sleep(0.05)
    # captura via PIL ImageGrab da regiao da janela
    from PIL import ImageGrab
    a.update_idletasks()
    x, y = a.winfo_rootx(), a.winfo_rooty()
    x2, y2 = a.winfo_rootx()+a.winfo_width(), a.winfo_rooty()+a.winfo_height()
    img = ImageGrab.grab(bbox=(x, y, x2, y2))
    img.save("C:/tmp/tela_debug.png")
    print(f"[{tag}] salvo C:/tmp/tela_{tag}.png  capa_lbl={a._capa_lbl is not None} "
          f"img={'None' if a._capa_img is None else a._capa_img.size}")
    a.after(200, a.destroy)

a.after(400, rodar)
a.mainloop()
