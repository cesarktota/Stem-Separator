# -*- coding: utf-8 -*-
"""Teste sessão 29: combobox de compasso do metrônomo + acentuação correta.
Verifica: (1) checkbox do stem funciona com o app corrigido; (2) o combobox
existe com os 6 compassos; (3) o padrão de acentos observado bate com o
compasso selecionado (3/4 => acento a cada 3; 6/8 => acentos nos índices 0,3)."""
import os, sys, time, ctypes
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
import app as appmod

user32 = ctypes.windll.user32
class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", ctypes.c_long), ("dy", ctypes.c_long),
                ("mouseData", ctypes.c_ulong), ("dwFlags", ctypes.c_ulong),
                ("time", ctypes.c_ulong), ("dwExtraInfo", ctypes.c_void_p)]
class INPUT(ctypes.Structure):
    _fields_ = [("type", ctypes.c_ulong), ("mi", MOUSEINPUT)]
def click(x, y):
    user32.SetCursorPos(x, y); time.sleep(0.06)
    for flag in (0x0002, 0x0004):
        user32.SendInput(1, ctypes.byref(INPUT(0, MOUSEINPUT(0, 0, 0, flag, 0, None))), ctypes.sizeof(INPUT))
        time.sleep(0.05)

ENTRADA = "C:/tmp/bpm_com_capa.mp3"
if not os.path.exists(ENTRADA):
    ENTRADA = os.path.abspath("_tmp/a.wav")

falhas = 0
a = appmod.App()
a.geometry("1000x700")
estado = {"fase": 0, "t0": 0.0}
acertos = {"seq": []}

def fase():
    global falhas
    try:
        _fase()
    except Exception:
        import traceback; print("EXC:", traceback.format_exc(), flush=True); falhas += 1
        estado["fase"] = 99; a.after(100, fim)

def _fase():
    global falhas
    f = estado["fase"]
    if f == 0:
        estado["t0"] = time.time()
        a.arquivo_entrada.set(ENTRADA)
        a._carregar_capa(ENTRADA)
        a._iniciar_separacao()
        estado["fase"] = 1
        a.after(300, fase)
    elif f == 1:
        if a.stems:
            estado["fase"] = 2
            a.after(300, fase)
        elif time.time() - estado["t0"] > 240:
            print("TIMEOUT separação", flush=True); falhas += 1; estado["fase"] = 99; a.after(100, fim)
        else:
            a.after(200, fase)
    elif f == 2:
        # (1) checkbox com clique real
        try:
            user32.SetForegroundWindow(a.winfo_id())
            a.attributes("-topmost", True); a.update(); a.attributes("-topmost", False); a.update()
        except Exception:
            pass
        cb0 = None
        for w in a._linhas_stems[0].winfo_children():
            if isinstance(w, __import__("customtkinter").CTkCheckBox):
                cb0 = w; break
        var0 = a.stems[0]["var"].get()
        rx, ry = cb0.winfo_rootx(), cb0.winfo_rooty()
        rw, rh = cb0.winfo_width(), cb0.winfo_height()
        click(rx + rw // 2, ry + rh // 2)
        a.update(); time.sleep(0.3); a.update()
        ok = a.stems[0]["var"].get() != var0
        print("checkbox clique real:", "OK" if ok else "FALHOU", flush=True)
        if not ok: falhas += 1
        # restaura
        if a.stems[0]["var"].get() != True:
            click(rx + rw // 2, ry + rh // 2)
            a.update()
        # (2) combobox de compasso
        a._abrir_metronomo()
        a.update()
        cb = getattr(a, "_met_compasso_cb", None)
        vals = list(cb._values) if cb is not None and hasattr(cb, "_values") else None
        print("combobox existe:", cb is not None, "| valores:", vals, flush=True)
        if cb is None or not vals or len(vals) != 6:
            falhas += 1
        else:
            esperado = set(appmod.COMPASSOS.keys())
            if set(vals) != esperado:
                print("FALHOU: valores != COMPASSOS", flush=True); falhas += 1
        estado["fase"] = 3
        a.after(200, fase)
    elif f == 3:
        # (3) padrão de acentos por compasso
        import customtkinter as ctk
        def roda(compasso, esperado_acentos, n_beats=24):
            a._met_compasso = compasso
            beats, accents = appmod.COMPASSOS[compasso]
            seq = acertos["seq"]; seq.clear()
            a._met_tocar_orig = getattr(a, "_met_tocar_orig", a._met_tocar)
            def grab(snd):
                # registra o índice de batida REAL do metrônomo (_met_prox),
                # não o índice do registro (que começa em fase arbitrária)
                seq.append((a._met_prox, snd is a._met_snd_accent))
            a._met_tocar = grab
            a._met_bpm = 240  # 4 batidas/s => 24 batidas em 6 s
            a._met_reanc = True
            if not a._met_ativo:
                a._met_alternar()
            time.sleep(n_beats / 4.0 + 0.8)
            a._met_parar()
            a._met_tocar = a._met_tocar_orig
            s = seq[:n_beats]
            pad = []
            for prox, acc in s:
                pad.append("A" if acc else ".")
            ok = True
            for prox, acc in s:
                esperado_acc = (prox % beats) in accents
                if acc != esperado_acc:
                    ok = False; break
            print(f"compasso {compasso}: padrão observado={''.join(pad)} => {'OK' if ok else 'FALHOU'}", flush=True)
            return ok
        if not roda("4/4", (0,)): falhas += 1
        if not roda("3/4", (0,)): falhas += 1
        if not roda("6/8", (0, 3)): falhas += 1
        if not roda("5/4", (0,)): falhas += 1
        estado["fase"] = 99
        a.after(300, fim)

def fim():
    print("TESTE METRONOMO S29:", "OK" if falhas == 0 else f"{falhas} FALHA(S)", flush=True)
    try:
        import pygame; pygame.mixer.quit()
    except Exception: pass
    a.destroy()

a.after(300, fase)
a.mainloop()
