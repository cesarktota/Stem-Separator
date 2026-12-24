# -*- coding: utf-8 -*-
"""
Utilitários de áudio para o Stem Separator.

Funções puras (sem UI): ler WAV, calcular picos para visualização de
waveform e gerar mixagens a partir de stems separados.
"""
import os
import wave

import numpy as np


def ler_wav_mono(caminho: str):
    """Lê um WAV e retorna (float32 mono em [-1,1], sample_rate, duração_s)."""
    with wave.open(caminho, "rb") as wf:
        n_ch = wf.getnchannels()
        sr = wf.getframerate()
        n_frames = wf.getnframes()
        raw = wf.readframes(n_frames)
    data = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    if n_ch > 1:
        data = data.reshape(-1, n_ch).mean(axis=1)
    duracao = n_frames / sr if sr else 0.0
    return data, sr, duracao


def calcular_picos(caminho: str, n_colunas: int = 600):
    """
    Calcula min/max por bloco de uma WAV para desenhar waveform.

    Retorna (mins, maxs) como arrays float32 em [-1, 1], com no máximo
    n_colunas elementos (blocks menores que n_colunas são repetidos).
    """
    data, sr, dur = ler_wav_mono(caminho)
    if len(data) == 0:
        return np.zeros(n_colunas, np.float32), np.zeros(n_colunas, np.float32), dur
    bloco = max(1, len(data) // n_colunas)
    n = (len(data) // bloco)
    matriz = data[: n * bloco].reshape(n, bloco)
    mins = matriz.min(axis=1).astype(np.float32)
    maxs = matriz.max(axis=1).astype(np.float32)
    if len(mins) < n_colunas:  # completa se o arquivo for muito curto
        pad = n_colunas - len(mins)
        mins = np.concatenate([mins, np.zeros(pad, np.float32)])
        maxs = np.concatenate([maxs, np.zeros(pad, np.float32)])
    return mins, maxs, dur


def gerar_mix(caminhos: list, destino: str):
    """
    Soma vários WAVs (stems) e grava um único WAV 16-bit em `destino`.

    Stems mais curtos são completados com silêncio; saída clipada em [-1, 1].
    Retorna o caminho gravado.
    """
    if not caminhos:
        raise ValueError("Nenhum stem para mixar")

    sinais = []
    sr_ref = None
    for c in caminhos:
        d, sr, _ = ler_wav_mono(c)
        sr_ref = sr_ref or sr
        sinais.append(d)

    tam = max(len(s) for s in sinais)
    soma = np.zeros(tam, dtype=np.float64)
    for s in sinais:
        soma[: len(s)] += s

    # Evita clipping grosseado: normaliza levemente se estourar muito
    pico = float(np.abs(soma).max()) if tam else 1.0
    if pico > 1.0:
        soma = soma / pico * 0.98

    pcm = (np.clip(soma, -1.0, 1.0) * 32767.0).astype(np.int16)
    with wave.open(destino, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr_ref)
        wf.writeframes(pcm.tobytes())
    return destino


def picos_do_mix(caminhos: list, n_colunas: int = 800):
    """
    Picos (min/max por bloco) da SOMA dos stems, sem gravar arquivo.
    Usado pelo waveform principal do player. Retorna (mins, maxs, duracao).
    """
    if not caminhos:
        return np.zeros(n_colunas, np.float32), np.zeros(n_colunas, np.float32), 0.0
    sinais = []
    sr_ref = 44100
    for c in caminhos:
        d, sr, dur = ler_wav_mono(c)
        if len(d):
            sr_ref = sr or sr_ref
            sinais.append(d)
    if not sinais:
        return np.zeros(n_colunas, np.float32), np.zeros(n_colunas, np.float32), 0.0
    tam = max(len(s) for s in sinais)
    soma = np.zeros(tam, dtype=np.float64)
    for s in sinais:
        soma[: len(s)] += s
    pico = float(np.abs(soma).max()) if tam else 1.0
    if pico > 1.0:
        soma = soma / pico * 0.98
    bloco = max(1, tam // n_colunas)
    n = tam // bloco
    matriz = soma[: n * bloco].reshape(n, bloco)
    mins = matriz.min(axis=1).astype(np.float32)
    maxs = matriz.max(axis=1).astype(np.float32)
    if len(mins) < n_colunas:
        pad = n_colunas - len(mins)
        mins = np.concatenate([mins, np.zeros(pad, np.float32)])
        maxs = np.concatenate([maxs, np.zeros(pad, np.float32)])
    dur = tam / float(sr_ref) if sr_ref else 0.0
    return mins, maxs, dur


def ler_audio_mono(caminho: str):
    """Lê qualquer formato suportado (WAV, MP3, FLAC, OGG) como mono.

    Retorna (float32 em [-1,1], sample_rate). Usa o módulo wave para WAV
    (nativo) e torchaudio (já embutido no app) para os demais."""
    ext = os.path.splitext(caminho)[1].lower()
    if ext == ".wav":
        dados, sr, _dur = ler_wav_mono(caminho)
        return dados, sr
    # MP3/FLAC/OGG: soundfile (libsndfile 1.2+) lê tudo nativamente;
    # fallback para torchaudio caso soe não esteja disponível.
    try:
        import soundfile as sf
        dados, sr = sf.read(caminho, dtype="float32", always_2d=True)
        mono = dados.mean(axis=1)
        return mono.astype(np.float32), int(sr)
    except Exception:
        pass
    import torchaudio
    wav, sr = torchaudio.load(caminho)
    if wav.ndim == 2:
        wav = wav.mean(dim=0, keepdim=True)
    return wav.squeeze(0).numpy().astype(np.float32), int(sr)


def estimar_bpm(caminho: str, bpm_min: int = 50, bpm_max: int = 220):
    """Estima o BPM de uma música analisando o áudio (não metadados).

    Técnica 100% numpy (sem dependências novas):
      1. Envelope de "onsets" via fluxo espectral (STFT com FFT própria)
      2. Autocorrelação do envelope nos lags correspondentes a BPM
    Retorna o BPM inteiro estimado, ou 0 se não conseguiu analisar.
    """
    try:
        dados, sr = ler_audio_mono(caminho)
    except Exception:
        return 0
    if len(dados) < sr * 2:  # precisa de pelo menos 2s
        return 0
    dados = dados.astype(np.float32)
    # reduz para ~11 kHz para acelerar (BPM não precisa de agudos)
    decimacao = max(1, int(round(sr / 11025.0)))
    if decimacao > 1:
        dados = dados[::decimacao]
        sr = max(1, int(round(sr / decimacao)))
    # --- envelope de onsets: fluxo espectral ---
    tam_j = 2048
    salto = 512
    n_j = (len(dados) - tam_j) // salto
    if n_j < 8:
        return 0
    moldura = np.lib.stride_tricks.as_strided(
        dados, shape=(n_j, tam_j),
        strides=(dados.strides[0] * salto, dados.strides[0])).copy()
    janela = np.hanning(tam_j).astype(np.float32)
    espectro = np.abs(np.fft.rfft(moldura * janela, axis=1))
    fluxo = np.maximum(np.diff(espectro, axis=0), 0.0).sum(axis=1)
    if fluxo.max() <= 0:
        return 0
    fluxo -= fluxo.mean()
    # --- autocorrelação nos lags de BPM ---
    fps = sr / float(salto)  # envelopes por segundo
    n = len(fluxo)
    max_lag = int(fps * 60.0 / bpm_min)
    min_lag = int(fps * 60.0 / bpm_max)
    if max_lag >= n or min_lag < 1:
        return 0
    fluxo_norm = fluxo - fluxo.mean()
    # FFT para autocorrelação rápida
    ac = np.fft.irfft(np.abs(np.fft.rfft(fluxo_norm, n=2 * n)) ** 2)[:n]
    ac[0] = 0.0
    ac_max = ac.max()
    if ac_max <= 0:
        return 0
    ac /= ac_max

    def ac_frac(pos):
        """Amostra a autocorrelação em posição fracionária (interp. linear) —
        evita erro de arredondamento quando lags de BPMs vizinhos caem
        no mesmo índice inteiro."""
        i = int(pos)
        if i < 0 or i + 1 >= n:
            return 0.0
        f = pos - i
        return ac[i] * (1 - f) + ac[i + 1] * f

    melhores = []
    for bpm in range(bpm_min, bpm_max + 1):
        lag = fps * 60.0 / bpm
        if lag < 1:
            continue
        # soma a correlação no lag do BPM e seus harmônicos (2x, 3x)
        score = 0.0
        for mult in (1, 2, 3, 4):
            pos = lag * mult
            if pos < n - 1:
                score += ac_frac(pos) / mult
        # leve preferência por BPMs "musicalmente comuns" (80-160) p/ desempatar
        score += 0.02 if 80 <= bpm <= 160 else 0.0
        melhores.append((score, bpm))
    if not melhores:
        return 0
    melhores.sort(key=lambda x: (-x[0],))
    return int(melhores[0][1])


def classificar_stem(nome: str) -> str:
    """
    Classifica o nome de um stem em uma categoria reconhecida.

    Retorna um de: "voz", "bateria", "baixo", "outros".
    Usado pelos presets rápidos ("remover apenas vocal", etc.).
    """
    n = nome.strip().lower()
    if any(k in n for k in ("vocal", "voz", "voice")):
        return "voz"
    if any(k in n for k in ("drum", "bateria", "perc")):
        return "bateria"
    if any(k in n for k in ("bass", "baixo")):
        return "baixo"
    return "outros"