# -*- coding: utf-8 -*-
"""Teste visual (sessão 16): a capa do MP3 DEVE aparecer como marca d'água
dentro dos waveforms. Abre o app, carrega um MP3 com capa vermelha embutida,
tira screenshot da janela e conta pixels avermelhados na área dos stems."""
import os, sys, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
import app as appmod
import audio_utils

MP3 = "C:/tmp/bpm_com_capa.mp3"
if not os.path.exists(MP3):
    print("SEM MP3 COM CAPA — pulei"); sys.exit(0)

falhas = 0
a = appmod.App()
a.geometry("1200x760")

def rodar():
    global falhas
    try:
        capa = audio_utils.extrair_capa_mp3(MP3)
        if capa is None:
            raise RuntimeError("extrair_capa_mp3 devolveu None")
        a._capa_img = capa
        a.wave.definir_capa(capa)
        # fluxo completo: separação automática ao abrir
        a.arquivo_entrada.set(MP3)
        a._iniciar_separacao()
        for _ in range(900):  # espera separação (até ~90s)
            a.update(); time.sleep(0.1)
            if a.stems:
                break
        if not a.stems:
            raise RuntimeError("separação não produziu stems")
        for _ in range(60):  # deixa waves desenharem
            a.update(); time.sleep(0.05)
        a.update()
        from PIL import ImageGrab
        x = a.winfo_rootx(); y = a.winfo_rooty()
        w = a.winfo_width(); h = a.winfo_height()
        shot = ImageGrab.grab((x, y, x + w, y + h))
        shot.save(os.path.join(os.path.dirname(__file__), "tela_capa_16.png"))
        px = shot.load()
        # A capa do MP3 de teste é AZUL (30,120,200); mesclada 22% sobre o
        # fundo escuro do tema vira ~(25,46,68). Conta pixels "azuis da capa"
        # (b dominando r e g) — exclui barras do waveform (61,67,81) e o
        # laranja da linha de posição.
        # Região: somente a faixa das linhas de stems (exclui a barra de
        # progresso azul do topo e os controles do player embaixo).
        # winfo_* é em pixels lógicos; o screenshot é em pixels físicos =>
        # escala via razão entre as dimensões.
        sx = shot.size[0] / max(1, a.winfo_width())
        sy = shot.size[1] / max(1, a.winfo_height())
        ry0 = int((min(s["wave"].winfo_rooty() for s in a.stems) - a.winfo_rooty()) * sy)
        ry1 = int((max(s["wave"].winfo_rooty() for s in a.stems) +
                   max(s["wave"].winfo_height() for s in a.stems) - a.winfo_rooty()) * sy)
        azuis = 0
        for yy in range(max(0, ry0 - 6), min(shot.size[1], ry1 + 6), 2):
            for xx in range(0, shot.size[0], 2):
                r, g, b = px[xx, yy][:3]
                if b > 55 and b > r + 25 and b > g + 10:
                    azuis += 1
        print(f"pixels azuis da capa (amostra 1/4): {azuis}")
        ok = azuis > 3000
        print("CAPA_VISIVEL_OK" if ok else "CAPA_FAIL")
        falhas += 0 if ok else 1
    except Exception as e:
        import traceback; traceback.print_exc()
        print("CAPA_VISIVEL_FAIL:", e)
        falhas += 1
    finally:
        a.after(100, a.destroy)

a.after(400, rodar)
a.mainloop()
sys.exit(0 if falhas == 0 else 1)