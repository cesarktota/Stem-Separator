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