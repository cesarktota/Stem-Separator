# -*- coding: utf-8 -*-
import os, sys, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import app as appmod
import customtkinter as ctk
from PIL import Image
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
    print("capa_img:", a._capa_img)
    print("capa_lbl:", a._capa_lbl)
    if a._capa_lbl is not None:
        # troca a imagem da label existente por uma vermelha viva
        img = Image.new("RGB", (a._capa_lbl.winfo_width(), max(a._capa_lbl.winfo_height(),10)), (255,0,0))
        cimg = ctk.CTkImage(light_image=img, dark_image=img, size=img.size)
        a._capa_lbl.configure(image=cimg)
        a._capa_lbl.lift()
    for _ in range(10): a.update(); time.sleep(0.05)
    from PIL import ImageGrab
    a.update_idletasks()
    x, y = a.winfo_rootx(), a.winfo_rooty()
    ImageGrab.grab(bbox=(x, y, x+a.winfo_width(), y+a.winfo_height())).save("_teste_ui/tela_probe.png")
    import numpy as np
    arr = np.asarray(Image.open("_teste_ui/tela_probe.png").convert("RGB"))
    red = (arr[:,:,0].astype(int) - arr[:,:,1].astype(int) > 40).sum()
    print("pixels muito vermelhos:", int(red))
    a.after(200, a.destroy)
a.after(400, rodar)
a.mainloop()
