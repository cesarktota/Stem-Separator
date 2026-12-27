# -*- coding: utf-8 -*-
"""Verifica: (1) mp3 SEM capa => painel com fundo do tema, zero magenta;
(2) troca de tema claro/escuro não vaza magenta; (3) capa reaparece ao abrir
arquivo com capa depois de um sem capa."""
import os, sys, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
import app as appmod

SEM = "C:/tmp/bpm.mp3"          # sem capa
COM = "C:/tmp/bpm_com_capa.mp3"  # com capa azul
falhas = 0

def conta_magenta(a):
    a.update()
    from PIL import ImageGrab
    x, y = a.winfo_rootx(), a.winfo_rooty()
    shot = ImageGrab.grab((x, y, x + a.winfo_width(), y + a.winfo_height()))
    px = shot.load()
    mag = 0
    for yy in range(0, shot.size[1], 3):
        for xx in range(0, shot.size[0], 3):
            r, g, b = px[xx, yy][:3]
            if r > 200 and b > 200 and g < 80:
                mag += 1
    return mag, shot

def espera_stems(a, n=900):
    for _ in range(n):
        a.update(); time.sleep(0.1)
        if a.stems:
            return True
    return False

a = appmod.App()
a.geometry("1200x760")

def rodar():
    global falhas
    try:
        # 1) arquivo SEM capa
        a.arquivo_entrada.set(SEM)
        a._iniciar_separacao()
        ok = espera_stems(a)
        if not ok:
            raise RuntimeError("sem separação (sem capa)")
        for _ in range(40): a.update(); time.sleep(0.05)
        mag, _ = conta_magenta(a)
        print(f"magenta (sem capa): {mag}")
        if mag > 0:
            print("FAIL: magenta visível com mp3 sem capa"); falhas += 1
        # 2) tema claro (sem capa)
        a._trocar_tema("Claro")
        for _ in range(20): a.update(); time.sleep(0.05)
        mag, _ = conta_magenta(a)
        print(f"magenta (tema claro, sem capa): {mag}")
        if mag > 0:
            print("FAIL: magenta no tema claro"); falhas += 1
        # 3) volta escuro e abre arquivo COM capa
        a._trocar_tema("Escuro")
        for _ in range(20): a.update(); time.sleep(0.05)
        a.arquivo_entrada.set(COM)
        a._iniciar_separacao()
        ok = espera_stems(a)
        if not ok:
            raise RuntimeError("sem separação (com capa)")
        for _ in range(40): a.update(); time.sleep(0.05)
        mag, shot = conta_magenta(a)
        print(f"magenta (com capa): {mag}")
        if mag > 0:
            print("FAIL: magenta visível com capa"); falhas += 1
        # conta azul da capa na região dos stems
        sx = shot.size[0] / max(1, a.winfo_width())
        sy = shot.size[1] / max(1, a.winfo_height())
        ry0 = int((min(s["wave"].winfo_rooty() for s in a.stems) - a.winfo_rooty()) * sy)
        ry1 = int((max(s["wave"].winfo_rooty() for s in a.stems) +
                   max(s["wave"].winfo_height() for s in a.stems) - a.winfo_rooty()) * sy)
        px = shot.load()
        azuis = 0
        for yy in range(max(0, ry0 - 6), min(shot.size[1], ry1 + 6), 2):
            for xx in range(0, shot.size[0], 2):
                r, g, b = px[xx, yy][:3]
                if b > 55 and b > r + 25 and b > g + 10:
                    azuis += 1
        print(f"pixels azuis da capa (região stems): {azuis}")
        if azuis < 3000:
            print("FAIL: capa não visível após troca de arquivo"); falhas += 1
        # 4) tema claro COM capa
        a._trocar_tema("Claro")
        for _ in range(20): a.update(); time.sleep(0.05)
        mag, _ = conta_magenta(a)
        print(f"magenta (tema claro, com capa): {mag}")
        if mag > 0:
            print("FAIL: magenta no tema claro com capa"); falhas += 1
        print("SEM_CAPA_E_TEMA_OK" if falhas == 0 else "SEM_CAPA_E_TEMA_FAIL")
    except Exception as e:
        import traceback; traceback.print_exc()
        print("FAIL:", e); falhas += 1
    finally:
        a.after(100, a.destroy)

a.after(400, rodar)
a.mainloop()
sys.exit(0 if falhas == 0 else 1)
