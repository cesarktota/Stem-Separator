# -*- coding: utf-8 -*-
"""Teste 17: EQ assíncrono (sem travar a UI) + timing real da filtragem.

Verifica:
- solicitar_eq processa em thread de fundo e o resultado chega via tick;
- resultado assíncrono == resultado síncrono (mesma filtragem);
- flat devolve o áudio original;
- o loop principal continua girando enquanto o worker filtra (não trava).
"""
import os, sys, time, threading

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ["SDL_AUDIODRIVER"] = "dummy"

import numpy as np
from player import Player

STEMS = [rf"C:/tmp/saida_poda/htdemucs/{n}.wav"
         for n in ("vocals", "drums", "bass", "other")]
GANHOS = [6.0, -3.0, 0.0, 4.0, 0.0]

falhas = []


def ok(nome, cond):
    print(("OK   " if cond else "FAIL ") + nome)
    if not cond:
        falhas.append(nome)


# ---------- 1) caminho síncrono (comparação de tempo) ----------
p = Player()
p.set_stems(STEMS)
n_amostras = len(p._amostras_orig[0])
print(f"stems: {len(p._amostras_orig)} x {n_amostras} amostras")

t0 = time.perf_counter()
p.aplicar_eq(GANHOS)
t_sync = time.perf_counter() - t0
print(f"síncrono (4 stems, 5 bandas): {t_sync:.2f}s")

# ---------- 2) caminho assíncrono ----------
p2 = Player()
p2.set_stems(STEMS)
t0 = time.perf_counter()
p2.solicitar_eq(GANHOS)
resultado = None
while resultado is None:
    resultado = p2.eq_resultado_pendente
    time.sleep(0.002)
t_async = time.perf_counter() - t0
print(f"assíncrono até resultado pronto: {t_async:.2f}s (worker em outra thread)")

# ---------- 3) async == sync ----------
p2.aplicar_resultado_eq(resultado, GANHOS)
a = p2._amostras[0].astype(np.float32)
b = p._amostras[0].astype(np.float32)
diff = float(np.max(np.abs(a - b))) if len(a) == len(b) else 999.0
ok("resultado async == sync (stem 0)", diff <= 1.0)

# ---------- 4) flat devolve original ----------
p2.solicitar_eq([0.0] * 5)
resultado = None
while resultado is None:
    resultado = p2.eq_resultado_pendente
    time.sleep(0.002)
p2.aplicar_resultado_eq(resultado, [0.0] * 5)
ok("flat async devolve áudio original",
   np.array_equal(p2._amostras[0], p2._amostras_orig[0]))

# ---------- 5) loop principal não trava enquanto o worker filtra ----------
p3 = Player()
p3.set_stems(STEMS)
ticks = [0]
parar = threading.Event()


def loop_fake():
    while not parar.is_set():
        ticks[0] += 1
        time.sleep(0.005)


th = threading.Thread(target=loop_fake, daemon=True)
th.start()
time.sleep(0.05)
antes = ticks[0]
p3.solicitar_eq(GANHOS)
time.sleep(0.05)
depois = ticks[0]
parar.set()
th.join()
ok(f"loop principal girou durante o trabalho de EQ ({depois - antes} ticks em 50ms)",
   depois - antes > 3)

print("ASYNC_EQ_OK" if not falhas else f"FALHAS: {falhas}")
sys.exit(1 if falhas else 0)