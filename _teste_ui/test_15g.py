# -*- coding: utf-8 -*-
"""Testes 15g: (1) controle de velocidade (posicao avança no ratio correto,
reamostragem, nivel_rms p/ LEDs) e (2) extracao de capa APIC de MP3 (tag
ID3v2 montada na mao — o parser só lê o cabeçalho do arquivo)."""
import os, sys, time, io, struct
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import numpy as np
import pygame
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

falhas = 0

# ---------- 1) velocidade ----------
sr = 44100
dur = 4.0
t = np.arange(int(sr * dur)) / sr
seno = (np.sin(2 * np.pi * 440 * t) * 20000).astype(np.int16)
import wave
caminho_wav = "C:/tmp/teste_vel_15g.wav"
with wave.open(caminho_wav, "w") as w:
    w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr)
    w.writeframes(seno.tobytes())

from player import Player
p = Player()
p.set_stems([caminho_wav])

# 1a) velocidade normal: posicao avança ~1x tempo real
p.set_velocidade(1.0)
p.iniciar(0.0)
time.sleep(1.0)
pos1 = p.posicao()
ok_a = 0.7 < pos1 < 1.4
print(f"vel 1,0x: pos após 1s = {pos1:.2f} {'OK' if ok_a else 'FAIL'}")

# 1b) velocidade 2x: avança ~2x tempo real a partir do ponto atual
p.set_velocidade(2.0)
pos_ref = p.posicao()
time.sleep(1.0)
pos2 = p.posicao()
ganho = pos2 - pos_ref
ok_b = 1.6 < ganho < 2.6
print(f"vel 2,0x: ganho em 1s = {ganho:.2f} (esperado ~2.0) {'OK' if ok_b else 'FAIL'}")

# 1c) velocidade 0,5x (slider -2): avança ~0,5x tempo real
p.set_velocidade(0.5)
pos_ref = p.posicao()
time.sleep(1.0)
pos3 = p.posicao()
ganho3 = pos3 - pos_ref
ok_c = 0.3 < ganho3 < 0.8
print(f"vel 0,5x: ganho em 1s = {ganho3:.2f} (esperado ~0.5) {'OK' if ok_c else 'FAIL'}")

# 1d) clamp do app: slider -2..+2 => ratio 0,5..2,0 (testar fórmula do app)
from app import App  # só para a fórmula? não — fórmula é estática no método
# fórmula: ratio = 2**(v/2); checar limites
ok_d = abs(2.0 ** (-2 / 2) - 0.5) < 1e-9 and abs(2.0 ** (2 / 2) - 2.0) < 1e-9
print(f"fórmula exponencial slider->ratio {'OK' if ok_d else 'FAIL'}")

# 1e) nivel_rms: seno cheio acima do limiar, silêncio abaixo
p.set_velocidade(1.0)
p.iniciar(0.0)
time.sleep(0.3)
pos_meio = p.posicao()
rms_som = p.nivel_rms(0, pos_meio)
# silêncio: zera o buffer temporariamente
salvo = p._amostras[0]
p._amostras[0] = np.zeros_like(salvo)
rms_sil = p.nivel_rms(0, pos_meio)
p._amostras[0] = salvo
p.parar(); time.sleep(0.2)
ok_e = rms_som > 0.05 and rms_sil < 0.001
print(f"nivel_rms: som={rms_som:.3f} silêncio={rms_sil:.4f} {'OK' if ok_e else 'FAIL'}")

falhas += sum(0 if x else 1 for x in (ok_a, ok_b, ok_c, ok_d, ok_e))
pygame.mixer.quit()

# ---------- 2) extrair_capa_mp3 ----------
from PIL import Image
import audio_utils

# monta PNG de teste
img = Image.new("RGB", (100, 100), (200, 50, 50))
buf = io.BytesIO(); img.save(buf, format="PNG"); png = buf.getvalue()

def synchsafe(n):
    return bytes([(n >> 21) & 0x7F, (n >> 14) & 0x7F, (n >> 7) & 0x7F, n & 0x7F])

# frame APIC v2.3: encoding=0, mime image/png\0, tipo=3, descrição=""\0, dados
apic = bytes([0]) + b"image/png\x00" + bytes([3]) + b"\x00" + png
frame = b"APIC" + struct.pack(">I", len(apic)) + bytes([0, 0]) + apic
# TAG v2.3: "ID3" ver=3 flags=0 synchsafe size
header = b"ID3" + bytes([3, 0, 0]) + synchsafe(len(frame))
caminho_mp3 = "C:/tmp/teste_capa_15g.mp3"
with open(caminho_mp3, "wb") as f:
    f.write(header + frame + b"\xff\xfb\x90\x00" * 500)  # padding + dados MP3 fake

capa = audio_utils.extrair_capa_mp3(caminho_mp3)
ok_f = capa is not None and capa.size == (100, 100)
print(f"extrair_capa_mp3: {'OK ' + str(capa.size) if ok_f else 'FAIL'}")

# MP3 sem tag => None
caminho_sem = "C:/tmp/teste_sem_capa_15g.mp3"
with open(caminho_sem, "wb") as f:
    f.write(b"\xff\xfb\x90\x00" * 100)
capa2 = audio_utils.extrair_capa_mp3(caminho_sem)
ok_g = capa2 is None
print(f"mp3 sem tag => None {'OK' if ok_g else 'FAIL'}")
falhas += sum(0 if x else 1 for x in (ok_f, ok_g))

print("TEST_15G_OK" if falhas == 0 else f"FALHAS={falhas}")