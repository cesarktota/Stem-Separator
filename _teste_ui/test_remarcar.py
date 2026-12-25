# -*- coding: utf-8 -*-
"""Regressão: desmarcar/remarcar stem durante reprodução não pode PAUSAR nem
dessincronizar o som. Na arquitetura 15f (canais SDL separados), alternar_stem
apenas ajusta o volume do canal ao vivo — o canal continua tocando sempre."""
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
    # desmarcar => volume 0 no canal, mas canal CONTINUA tocando (busy True)
    p.alternar_stem(0, False)
    time.sleep(0.4)
    b1 = pygame.mixer.get_busy()
    v1 = p._sons[0].get_volume() if p._sons[0] else None
    # remarcar => volume volta ao vivo, SEM reiniciar o canal
    pos_antes = p.posicao()
    p.alternar_stem(0, True)
    time.sleep(0.4)
    b2 = pygame.mixer.get_busy()
    v2 = p._sons[0].get_volume() if p._sons[0] else None
    pos_depois = p.posicao()
    # o canal nunca pode parar entre desmarcar e remarcar
    ok = b1 and b2 and v1 == 0.0 and v2 is not None and v2 > 0.0 and pos_depois >= pos_antes
    falhas += 0 if ok else 1
    print(f"ciclo {ciclo}: desmarcado busy={b1} vol={v1}, remarcado busy={b2} vol={v2} "
          f"pos {pos_antes:.2f}->{pos_depois:.2f} {'OK' if ok else 'FAIL'}")
p.parar()
time.sleep(0.2)
print("busy apos parar:", pygame.mixer.get_busy())
pygame.mixer.quit()
print("REMARK_REGRAO_OK" if falhas == 0 else f"FALHAS={falhas}")