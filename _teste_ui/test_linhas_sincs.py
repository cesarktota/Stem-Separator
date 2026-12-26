# -*- coding: utf-8 -*-
"""Regressão 15g-b: as linhas de posição (laranja) dos waveforms dos STEMS
devem se mover junto com a principal durante a reprodução, e a capa do MP3
deve preencher todo o fundo (esticada)."""
import os, sys, time, io, struct
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import app as appmod

STEM = "C:/tmp/saida_poda/htdemucs/vocals.wav"
if not os.path.exists(STEM):
    print("SEM STEM DE TESTE — pulei"); sys.exit(0)

falhas = 0
a = appmod.App()
a.geometry("1080x720")

def x_linha(wave):
    """Fração 0..1 da linha de posição (x/largura do canvas) do waveform."""
    try:
        if wave._linha_pos is None:
            return -1.0
        coords = wave.coords(wave._linha_pos)
        if not coords:
            return -1.0
        w = max(wave.winfo_width(), 1)
        return coords[0] / w
    except Exception:
        return -1.0

def rodar():
    global falhas
    try:
        # Mesma ordem do fluxo real (_separacao_ok): limpar => adicionar => carregar player
        a._limpar_stems()
        a._adicionar_stem("vocals", STEM)
        a._adicionar_stem("drums", STEM)
        a.player.set_stems([STEM, STEM])
        a._montar_wave_principal([STEM, STEM])
        # espera picos carregarem
        for _ in range(40):
            a.update(); time.sleep(0.05)
        # toca
        a._play_pause()
        for _ in range(24):  # deixa o tick rodar processando o loop de eventos
            a.update(); time.sleep(0.05)
        # captura x das linhas: principal + 2 stems
        xs = [x_linha(a.wave)] + [x_linha(s["wave"]) for s in a.stems]
        mov = all(f > 0.001 for f in xs)
        iguais = (max(xs) - min(xs)) < 0.01 if mov else False
        print(f"frações={[f'{f:.4f}' for f in xs]} mov={'OK' if mov else 'FAIL'} "
              f"iguais={'OK' if iguais else 'FAIL'}")
        a._parar()
        # --- capa esticada preenche o fundo ---
        # gera mp3 fake com capa e aplica
        from PIL import Image
        img = Image.new("RGB", (200, 200), (30, 120, 200))
        a._capa_img = img
        a._aplicar_capa_fundo()
        a.update(); time.sleep(0.5); a.update()
        lbl = a._capa_lbl
        ok_capa = lbl is not None
        if ok_capa:
            try:
                lw = lbl.winfo_width(); lw_frame = a.frame_stems.winfo_width()
                ok_capa = lw >= lw_frame - 4
                print(f"capa largura lbl={lw} frame={lw_frame} {'OK' if ok_capa else 'FAIL'}")
            except Exception as e:
                ok_capa = False
                print("capa FAIL:", e)
        else:
            print("capa FAIL: sem label")
        falhas += sum(0 if b else 1 for b in (mov, iguais, ok_capa))
        print("LINHAS_SINCS_OK" if falhas == 0 else f"FALHAS={falhas}")
    finally:
        a.destroy()

a.after(300, rodar)
a.mainloop()