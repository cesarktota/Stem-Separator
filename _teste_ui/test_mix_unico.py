# -*- coding: utf-8 -*-
"""Teste do mix único (sessão 15e): verifica que o buffer reproduzido é a SOMA
dos stems ativos com seus ganhos — ou seja, sync amostra-a-amostra garantida.

Gera 2 stems sintéticos (440 Hz e 880 Hz), carrega no Player e inspeciona
o buffer gerado por _montar_mix()."""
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


def le_mix(p, dados_bytes):
    """Decodifica o buffer do mixer para mono float (-1..1)."""
    arr = np.frombuffer(dados_bytes, dtype=np.int16).astype(np.float64) / 32767.0
    if p._mix_ch == 2:
        arr = arr.reshape(-1, 2)[:, 0]
    return arr


tmp = tempfile.mkdtemp(prefix="mixtest_")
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

# 1) Mix completo = soma dos dois (tolerância por clipping/resample do mixer)
dados = p._montar_mix(0)
checa("mix completo não vazio", dados is not None and len(dados) > 0)
mix = le_mix(p, dados)
import audio_utils
voz, _, _ = audio_utils.ler_wav_mono(f1)
voz = (voz * 32767.0).astype(np.int16).astype(np.float64) / 32767.0
bat, _, _ = audio_utils.ler_wav_mono(f2)
bat = (bat * 32767.0).astype(np.int16).astype(np.float64) / 32767.0
n = min(len(mix), len(voz), len(bat))
soma = np.clip(voz[:n] + bat[:n], -1.0, 1.0)
er = np.max(np.abs(mix[:n] - soma))
checa(f"soma correta (erro máx {er:.4f})", er < 0.02)

# 2) Mute do stem 0 => mix == só bateria
p.alternar_stem(0, False)
p.recarregar_mix()
mix = le_mix(p, p._montar_mix(0))
n = min(len(mix), len(bat))
er = np.max(np.abs(mix[:n] - bat[:n]))
checa(f"mute => só o outro stem (erro {er:.4f})", er < 0.02)

# 3) Volume 0.5 no stem 1 => escala pela metade
p.alternar_stem(0, True)
p.set_volume_stem(1, 0.5)
mix = le_mix(p, p._montar_mix(0))
n = min(len(mix), len(voz), len(bat))
soma2 = np.clip(voz[:n] + bat[:n] * 0.5, -1.0, 1.0)
er = np.max(np.abs(mix[:n] - soma2))
checa(f"volume por stem aplicado (erro {er:.4f})", er < 0.02)

# 4) Tocar de verdade: um único canal SDL tocando
p.set_volume_stem(1, 1.0)
p.iniciar(0.0)
time.sleep(0.3)
checa("pygame tocando (get_busy)", bool(pygame.mixer.get_busy()))
checa("player.tocando", p.tocando)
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

print("MIX_UNICO_OK" if falhas == 0 else f"FALHAS={falhas}")