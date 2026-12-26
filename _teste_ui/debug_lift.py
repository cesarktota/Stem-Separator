# -*- coding: utf-8 -*-
import os, sys, time, struct
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import app as appmod
import tkinter.filedialog
tkinter.filedialog.askopenfilename = lambda **kw: "C:/tmp/bpm_com_capa.mp3"
a = appmod.App()
a.geometry("1400x900")
def rodar():
    a._escolher_arquivo()
    for _ in range(300):
        a.update(); time.sleep(0.05)
        if a.stems: break
    time.sleep(1.0)
    for _ in range(20): a.update(); time.sleep(0.05)
    # empilha os filhos na ordem invertida p/ testar visibilidade
    if a._capa_lbl is not None:
        a._capa_lbl.lift()
    for _ in range(20): a.update(); time.sleep(0.05)
    from PIL import ImageGrab
    a.update_idletasks()
    x, y = a.winfo_rootx(), a.winfo_rooty()
    img = ImageGrab.grab(bbox=(x, y, x+a.winfo_width(), y+a.winfo_height()))
    img.save("_teste_ui/tela_lift.png")
    print("capa_lbl:", a._capa_lbl is not None, "stems:", len(a.stems))
    a.after(200, a.destroy)
a.after(400, rodar)
a.mainloop()
