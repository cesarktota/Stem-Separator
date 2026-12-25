# -*- coding: utf-8 -*-
"""Teste da arquitetura de canais separados (sessão 15f): cada stem é um canal
SDL próprio; mudo/volume ajustam set_volume AO VIVO (o canal continua tocando,
nada é reiniciado => zero pausas). Verifica também que todos os canais tocam."""
import os, sys, time, wave, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import numpy as np
import pygame
from player import Player

SR = 44100
DUR = 1.0  # s


def gera_wav(caminho, freq, amp=0.4):
    t = np.arange(int(SR * DUR)) / SR
    x = (amp * np.sin(2 * np.pi * freq * t) * 32767).astype(np.int16)
    with wave.open(caminho, "w") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes(x.tobytes())


tmp = tempfile.mkdtemp(prefix="canais_")
f1 = os.path.join(tmp, "voz.wav")
f2 = os.path.join(tmp, "bateria.wav")
gera_wav(f1, 440.0)
gera_wav(f2, 880.0)

falhas = 0


def checa(nome, cond):
    global falhas
    print(f"{'OK ' if cond else 'FAIL'} {nome}")
    falhas += 0 if cond else 1


p = Player()
p.set_stems([f1, f2])
checa("2 stems carregados", len(p._amostras) == 2)
checa("duração ~1s", abs(p.duracao - DUR) < 0.05)

# 1) Tocar: ambos os canais ativos
p.iniciar(0.0)
time.sleep(0.3)
checa("pygame tocando (get_busy)", bool(pygame.mixer.get_busy()))
checa("player.tocando", p.tocando)
checa("2 sons criados", sum(1 for s in p._sons if s is not None) == 2)

# 2) Mudo (desmarcar) => volume 0 do canal, MAS o canal continua tocando
p.alternar_stem(0, False)
checa("mudo registrado", p.mudos[0] is True)
v0 = p._sons[0].get_volume() if p._sons[0] else None
checa(f"canal mudo com volume 0 (vol={v0})", v0 == 0.0)
checa("ainda tocando após mudo (sem parar)", bool(pygame.mixer.get_busy()))

# 3) Remudo => volume restaurado (mestre * individual)
p.alternar_stem(0, True)
v0b = p._sons[0].get_volume() if p._sons[0] else None
checa(f"remudo restaura volume (vol={v0b})", v0b is not None and v0b > 0)

# 4) Volume por stem AO VIVO (sem reiniciar): ajusta set_volume do canal
p.set_volume(1.0)          # mestre 100%
p.set_volume_stem(1, 0.5)
v1 = p._sons[1].get_volume() if p._sons[1] else None
checa(f"volume por stem aplicado (vol={v1})", v1 is not None and abs(v1 - 0.5) < 0.01)
p.set_volume_stem(1, 1.0)

# 5) Posição avança; pausa congela; retomar volta; seek reposiciona
pos1 = p.posicao()
time.sleep(0.3)
checa(f"posição avança ({pos1:.2f} -> {p.posicao():.2f})", p.posicao() > pos1)
p.pausar()
time.sleep(0.1)
pa = p.posicao()
time.sleep(0.2)
checa("posição congela pausado", abs(p.posicao() - pa) < 0.01)
p.retomar()
time.sleep(0.2)
checa("retomar volta a tocar", bool(pygame.mixer.get_busy()) and p.posicao() > pa)
p.seek(0.5)
time.sleep(0.1)
checa(f"seek reposiciona (~0.5s: {p.posicao():.2f})", abs(p.posicao() - 0.5) < 0.15)
p.parar()
time.sleep(0.1)
checa("parar => não busy", not pygame.mixer.get_busy())
pygame.mixer.quit()

print("CANAIS_SEPARADOS_OK" if falhas == 0 else f"FALHAS={falhas}")