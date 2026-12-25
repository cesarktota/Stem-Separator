# -*- coding: utf-8 -*-
"""Regressão: desmarcar/remarcar stem durante reprodução deve manter o som tocando.
Bug corrigido: alternar_stem usava _vol_efetivo(i) com variável inexistente,
NameError engolido pelo try/except => stem nunca religava."""
import os, sys, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pygame
from player import Player

STEM = "C:/tmp/saida_poda/htdemucs/vocals.wav"
if not os.path.exists(STEM):
    print("SEM STEM DE TESTE — pulei"); sys.exit(0)

p = Player()
p.set_stems([STEM])
p.iniciar(0.0)
time.sleep(0.8)
falhas = 0
for ciclo in range(3):
    p.alternar_stem(0, False)
    time.sleep(0.4)
    b1 = pygame.mixer.get_busy()
    p.alternar_stem(0, True)
    time.sleep(0.4)
    b2 = pygame.mixer.get_busy()
    ok = (not b1) and b2
    falhas += 0 if ok else 1
    print(f"ciclo {ciclo}: desmarcado busy={b1}, remarcado busy={b2} {'OK' if ok else 'FAIL'}")
p.parar()
time.sleep(0.2)
print("busy apos parar:", pygame.mixer.get_busy())
pygame.mixer.quit()
print("REMARK_REGRAO_OK" if falhas == 0 else f"FALHAS={falhas}")