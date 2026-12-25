# -*- coding: utf-8 -*-
"""Regressão: desmarcar/remarcar stem durante reprodução deve manter o som tocando.

Na arquitetura de sessão 15e (mix único), alternar_stem só registra estado e
o app chama recarregar_mix() (coalescido) para aplicar ao vivo. Este teste
simula esse fluxo chamando recarregar_mix() após cada alternar_stem()."""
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
    p.recarregar_mix()
    time.sleep(0.4)
    b1 = pygame.mixer.get_busy()
    p.alternar_stem(0, True)
    p.recarregar_mix()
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