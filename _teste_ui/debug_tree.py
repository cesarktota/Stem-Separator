# -*- coding: utf-8 -*-
import os, sys, time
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
    fs = a.frame_stems
    print("frame_stems:", fs.winfo_width(), "x", fs.winfo_height(), "children:", len(fs.winfo_children()))
    for i, c in enumerate(fs.winfo_children()):
        try:
            cls = c.__class__.__name__
            print(f"  [{i}] {cls} {c.winfo_width()}x{c.winfo_height()} mapped={c.winfo_ismapped()} y={c.winfo_y()} fg={c.cget('fg_color') if hasattr(c,'cget') else '?'}")
        except Exception as e:
            print(f"  [{i}] ERRO {e}")
    # stacking order real via tk
    try:
        kids = [str(c) for c in fs.winfo_children()]
        order = a.tk.call('stackorder', '.', *kids) if False else None
    except Exception:
        pass
    a.after(200, a.destroy)
a.after(400, rodar)
a.mainloop()
