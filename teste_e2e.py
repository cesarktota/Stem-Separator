# -*- coding: utf-8 -*-
"""Teste ponta-a-ponta: gera um MP3 sintético e roda a separação com GPU."""
import os, sys, time, wave
import numpy as np
import lameenc

SR = 44100
DUR = 6.0
PASTA_TESTE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "stems_teste")


def gerar_mp3_teste(caminho):
    t = np.linspace(0, DUR, int(SR * DUR), endpoint=False)
    baixo = 0.4 * np.sin(2 * np.pi * 110 * t) * np.exp(-t / 3.0)
    vibr = 1 + 0.02 * np.sin(2 * np.pi * 5 * t)
    voz = 0.3 * np.sin(2 * np.pi * 220 * vibr * t) + 0.2 * np.sin(2 * np.pi * 440 * vibr * t)
    bateria = np.zeros_like(t)
    beat = int(SR * 0.5)
    for i in range(0, len(t), beat):
        seg = min(2000, len(t) - i)
        bateria[i:i + seg] = np.sin(2 * np.pi * 60 * np.arange(seg) / SR) * np.exp(-np.arange(seg) / 300)
    rng = np.random.default_rng(42)
    ruido = 0.05 * rng.standard_normal(len(t)) * (np.sin(2 * np.pi * 4 * t) > 0)
    mono = baixo + voz + bateria + ruido
    right = 0.9 * mono + 0.1 * np.roll(mono, 100)

    enc = lameenc.Encoder()
    enc.set_bit_rate(192)
    enc.set_in_sample_rate(SR)
    enc.set_channels(2)
    enc.set_quality(2)
    data = np.empty(mono.shape[0] * 2, dtype=np.float32)
    data[0::2] = mono
    data[1::2] = right
    pcm = (np.clip(data, -1, 1) * 32767).astype(np.int16).tobytes()
    mp3_bytes = enc.encode(pcm)
    mp3_bytes += enc.flush()
    with open(caminho, "wb") as f:
        f.write(bytes(mp3_bytes))
    print(f"[OK] MP3 de teste criado: {caminho} ({os.path.getsize(caminho)} bytes)")


def testar_separacao(mp3):
    import torch
    print(f"torch {torch.__version__} | CUDA: {torch.cuda.is_available()}"
          f"{' | ' + torch.cuda.get_device_name(0) if torch.cuda.is_available() else ''}")

    import demucs.separate
    saida = PASTA_TESTE
    os.makedirs(saida, exist_ok=True)
    args = ["-n", "htdemucs", "-o", saida, "--filename", "{stem}.{ext}", mp3]

    t0 = time.time()
    demucs.separate.main(args)
    dt = time.time() - t0
    print(f"[OK] Separação concluída em {dt:.1f}s")

    wavs = []
    for raiz, _, arquivos in os.walk(saida):
        for f in arquivos:
            if f.lower().endswith(".wav"):
                wavs.append(os.path.join(raiz, f))
    wavs.sort()
    print(f"[OK] {len(wavs)} stem(s) gerados:")
    for w in wavs:
        with wave.open(w, "rb") as wf:
            print(f"     - {os.path.basename(w)}: {wf.getnframes()} frames, "
                  f"{wf.getnchannels()} canais, {wf.getframerate()} Hz")
    assert len(wavs) >= 4, "Esperava ao menos 4 stems"
    print("[SUCESSO] Pipeline ponta-a-ponta funcionando!")


if __name__ == "__main__":
    mp3 = os.path.join(PASTA_TESTE, "teste_entrada.mp3")
    os.makedirs(PASTA_TESTE, exist_ok=True)
    gerar_mp3_teste(mp3)
    testar_separacao(mp3)