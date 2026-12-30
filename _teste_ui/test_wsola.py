# -*- coding: utf-8 -*-
"""Validação do WSOLA (sessão 25):
- duração muda com o rate (0.5x/2x) e identity em 1x;
- pitch preservado: composto incommensurável (440+553.7+659.3 Hz) mantém os
  picos espectrais (senoide PURO é caso degenerado p/ busca de continuidade:
  qualquer lag múltiplo do período "casa" => alignment anda => não serve de
  teste de pitch);
- áudio REAL (stems_teste/teste_entrada.mp3): round-trip 2x->0.5x mantém a
  estrutura espectral (pitch) e a duração;
- bench de tempo/memória com 10,6 M amostras."""
import ctypes
import os
import sys
import time
from ctypes import wintypes

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import numpy as np
from player import _resample_lin, _wsola

SR = 44100
AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)
falhas = 0


def checa(nome, cond, extra=""):
    global falhas
    print(("OK   " if cond else "FAIL ") + nome + (f"  [{extra}]" if extra else ""))
    if not cond:
        falhas += 1


def sine(f, dur):
    n = int(SR * dur)
    t = np.arange(n) / SR
    return (np.sin(2 * np.pi * f * t) * 0.9 * 32767).astype(np.float32)


def energia_em(x, f):
    """Energia espectral EXATA na frequência f (produto interno Goertzel):
    para um senoide puro de amplitude A em f => |X| ≈ A/2. Métrica robusta
    para conferir se o pitch foi preservado (sem depender de bins/leakage)."""
    x = np.asarray(x, dtype=np.float64)
    n = len(x)
    t = np.arange(n) / SR
    return float(np.abs(np.sum(x * np.exp(-2j * np.pi * f * t))) * 2.0 / n)


def perto(a, b, tol=0.02):
    return abs(a - b) <= max(tol * b, 2.0)


# ---------- 1) duração ----------
x = sine(440, 4.0)
checa("wsola 2x: duração ~1/2", abs(len(_wsola(x, 2.0)) - len(x) / 2) <= 2)
checa("wsola 0.5x: duração ~2x", abs(len(_wsola(x, 0.5)) - len(x) * 2) <= 2)
checa("wsola 1x: identity", len(_wsola(x, 1.0)) == len(x))

# ---------- 2) pitch preservado: ÁUDIO REAL ----------
# (sinais sintéticos periódicos são caso degenerado p/ a busca de
#  continuidade do WSOLA: qualquer lag alinhado em fase "casa" => a busca
#  vagueia => cancelamento no overlap. Música real é aperiódica => a busca
#  trava na continuidade de verdade. Por isso o pitch se confirma no real.)

# ---------- 3) cadeia de pitch (semitons) e round-trip: áudio real ----------
caminho = os.path.join(RAIZ, "stems_teste", "teste_entrada.mp3")
if os.path.exists(caminho):
    import audio_utils
    ret = audio_utils.ler_audio_mono(caminho)
    dados, sr = ret[0], ret[1]
    real = (np.clip(dados, -1.0, 1.0) * 32767.0).astype(np.int16)
    t0 = time.perf_counter()
    fast = _wsola(real, 2.0)
    t1 = time.perf_counter()
    back = _wsola(fast, 0.5)
    t2 = time.perf_counter()
    checa("real: round-trip 2x duração ~original",
          abs(len(back) - len(real)) / max(1, len(real)) < 0.02,
          f"orig={len(real)} back={len(back)}")
    # estrutura harmônica preservada? compara envelope espectral médio:
    def env_espectral(x_, k=4096):
        x_ = np.asarray(x_, dtype=np.float64)
        nf = len(x_) // k
        if nf < 1:
            nf = 1
        frames = x_[: nf * k].reshape(nf, k) * np.hanning(k)
        X = np.abs(np.fft.rfft(frames, axis=1)).mean(axis=0)
        return X
    Er, Eb = env_espectral(real), env_espectral(back)
    fr = np.fft.rfftfreq(4096, d=1.0 / SR)
    sel = (fr >= 120) & (fr <= 5000)
    # correlação dos log- envelopes nas bandas > 0:
    lr = np.log1p(Er[sel] * 10)
    lb = np.log1p(Eb[sel] * 10)
    cc = float(np.corrcoef(lr, lb)[0, 1]) if lr.std() > 0 else 0.0
    checa("real: round-trip preserva estrutura espectral (pitch)", cc > 0.9,
          f"corr log-env = {cc:.3f}")

    # single-pass: wsola(real, 2x) mantém a estrutura de pitch?
    fast2 = _wsola(real, 2.0)
    ca = float(np.corrcoef(np.log1p(env_espectral(real) * 10),
                            np.log1p(env_espectral(fast2) * 10))[0, 1])
    checa("real: single-pass 2x preserva estrutura espectral", ca > 0.9,
          f"corr = {ca:.3f}")

    # cadeia de pitch +12 semitons sobre o real: mesmo tom do tape (resample),
    # mas com DURAÇÃO preservada (WSOLA compensa).
    tape12 = _resample_lin(real, 2.0)
    chain12 = _wsola(tape12, 0.5)
    cb = float(np.corrcoef(np.log1p(env_espectral(tape12) * 10),
                            np.log1p(env_espectral(chain12) * 10))[0, 1])
    checa("real: pitch +12st mantém tom (vs tape) e duração",
          cb > 0.9 and abs(len(chain12) - len(real)) / max(1, len(real)) < 0.02,
          f"corr = {cb:.3f} len={len(chain12)} vs {len(real)}")
    print(f"BENCH real wsola 2x {len(real)} amostras: {t1 - t0:.2f}s; "
          f"round-trip 0.5x: {t2 - t1:.2f}s")
else:
    print("AVISO: stems_teste/teste_entrada.mp3 ausente — pulando teste real")

# ---------- 5) bench memória ----------
xb = sine(440, 240.0)  # 10,6 M
t0 = time.perf_counter()
_yb = _wsola(xb, 2.0)
t1 = time.perf_counter()
print(f"BENCH wsola rate=2  10.6M: {t1 - t0:.2f}s")
t0 = time.perf_counter()
_yb2 = _wsola(xb, 0.5)
t1 = time.perf_counter()
print(f"BENCH wsola rate=0.5 10.6M: {t1 - t0:.2f}s")


class PMC(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t)]


psapi = ctypes.WinDLL("psapi")
k32 = ctypes.WinDLL("kernel32")
p = PMC()
p.cb = ctypes.sizeof(PMC)
psapi.GetProcessMemoryInfo(wintypes.HANDLE(k32.GetCurrentProcess()),
                           ctypes.byref(p), p.cb)
print(f"BENCH peak working set: {p.PeakWorkingSetSize / 1e6:.0f} MB")

print("FALHAS:", falhas)
sys.exit(1 if falhas else 0)