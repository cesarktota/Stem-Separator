# -*- coding: utf-8 -*-
"""Testes do equalizador de 5 bandas (sessão 16):
- curva_eq flat com ganhos 0; boost/corte nos centros corretos;
- Player.aplicar_eq altera as amostras de verdade;
- reset flat devolve o áudio original;
- EQ + velocidade juntos não quebram;
- set_stems reseta o EQ (nova música => flat)."""
import os, sys
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import numpy as np
import wave

from player import Player, curva_eq, BANDAS_EQ_HZ

SR = 44100
falhas = 0

def checa(nome, cond):
    global falhas
    print(("OK   " if cond else "FAIL ") + nome)
    if not cond:
        falhas += 1

# ---------- 1) curva_eq ----------
f = np.fft.rfftfreq(8192, d=1.0 / SR)
mag = curva_eq([0.0] * 5, SR, f)
checa("curva flat (ganhos 0) => magnitude 1", bool(np.allclose(mag, 1.0, atol=1e-9)))

boost = 10 ** (12 / 20)  # ~3.98x
mag = curva_eq([12.0, 0, 0, 0, 0], SR, f)
i60 = int(np.argmin(np.abs(f - 60)))
checa(f"+12 dB em 60 Hz => ~{boost:.2f}x no centro (medido {mag[i60]:.2f}x)",
      abs(mag[i60] / boost - 1.0) < 0.02)
i10k = int(np.argmin(np.abs(f - 10000)))
checa("longe da banda (10 kHz) => ~1x", abs(mag[i10k] - 1.0) < 0.05)

mag = curva_eq([0, 0, 0, 0, -12.0], SR, f)
i14k = int(np.argmin(np.abs(f - 14000)))
checa(f"-12 dB em 14 kHz => ~{1/boost:.3f}x no centro (medido {mag[i14k]:.3f}x)",
      abs(mag[i14k] - 1.0 / boost) < 0.02)

# ---------- 2) Player.aplicar_eq com senoide real ----------
t = np.arange(SR) / SR  # 1 segundo
x = (np.sin(2 * np.pi * 60 * t) * 0.05 * 32767).astype(np.int16)
caminho_wav = "C:/tmp/teste_eq_16.wav"
with wave.open(caminho_wav, "w") as w:
    w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR)
    w.writeframes(x.tobytes())

p = Player()
p.set_stems([caminho_wav])
checa("set_stems carrega 1 stem", len(p._amostras) == 1)
orig = p._amostras[0].copy()

# 2a) boost +12 dB na banda de 60 Hz => amplitude ~4x
p.aplicar_eq([12.0, 0, 0, 0, 0])
y = p._amostras[0].astype(np.float64) / 32767.0
rms = float(np.sqrt(np.mean(y ** 2)))
amp = rms * np.sqrt(2)  # amplitude da senoide
checa(f"aplacar_eq +12dB@60Hz: amplitude {amp:.3f} (esperado ~{0.05*boost:.3f})",
      abs(amp - 0.05 * boost) / (0.05 * boost) < 0.05)

# 2b) reset flat => volta ao original (mesmo objeto/conteúdo)
p.aplicar_eq([0.0] * 5)
checa("reset flat devolve áudio original", np.array_equal(p._amostras[0], orig))

# 2c) corte -12 dB em 60 Hz => amplitude ~0,25x
p.aplicar_eq([-12.0, 0, 0, 0, 0])
y = p._amostras[0].astype(np.float64) / 32767.0
rms = float(np.sqrt(np.mean(y ** 2)))
amp = rms * np.sqrt(2)
checa(f"aplacar_eq -12dB@60Hz: amplitude {amp:.4f} (esperado ~{0.05/boost:.4f})",
      abs(amp - 0.05 / boost) / (0.05 / boost) < 0.05)
p.aplicar_eq([0.0] * 5)

# ---------- 3) EQ + velocidade juntos ----------
p.set_velocidade(2.0)
p.aplicar_eq([6.0, 0, 0, 0, 6.0])
checa("EQ + velocidade 2x sem erro", len(p._amostras) == 1 and p.velocidade == 2.0)
p.set_velocidade(1.0)
p.aplicar_eq([0.0] * 5)

# ---------- 4) nova música reseta EQ ----------
p.aplicar_eq([10.0, 0, 0, 0, 0])
checa("eq_ativo True após boost", p.eq_ativo)
p.set_stems([caminho_wav])  # nova música
checa("set_stems reseta EQ para flat", not p.eq_ativo and
      all(abs(g) < 1e-9 for g in p._eq_db))

# ---------- 5) ganhos fora da faixa são clampados ----------
p.aplicar_eq([99.0, -99.0, 0, 0, 0])
checa("ganhos clampados em ±24 dB", all(abs(g) <= 24.0 for g in p._eq_db))

print("EQ_OK" if falhas == 0 else f"FALHAS: {falhas}")
sys.exit(0 if falhas == 0 else 1)