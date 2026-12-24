# -*- coding: utf-8 -*-
"""
Player de áudio (pygame) com seek, pause e posição em segundos.

A posição é calculada com um relógio próprio (time.monotonic), não com
pygame.mixer.music.get_pos(), porque get_pos não reflete o offset de seek
e não congela durante pause. O seek em si usa music.play(start=segundos),
validado empiricamente no pygame 2.6.1 (start em segundos).
"""
import os
import time

import pygame


class Player:
    """Toca um arquivo WAV/MP3 por vez, com posição consultável."""

    def __init__(self):
        pygame.mixer.init(frequency=44100, size=-16, channels=2, buffer=2048)
        self.caminho: str | None = None
        self.duracao: float = 0.0
        self.volume: float = 0.8
        self._seek_base: float = 0.0   # posição (s) onde a reprodução atual começou
        self._t0: float | None = None  # monotonic do início da reprodução atual
        self._pausado: bool = False

    # ---------------- estado ----------------
    @property
    def tocando(self) -> bool:
        return self._t0 is not None and not self._pausado

    @property
    def ativo(self) -> bool:
        """Há um arquivo carregado (tocando, pausado ou terminou)."""
        return self.caminho is not None

    def posicao(self) -> float:
        """Posição atual em segundos (clampada à duração, se conhecida)."""
        if self._t0 is None:
            return min(self._seek_base, self.duracao) if self.duracao else self._seek_base
        if self._pausado:
            return self._seek_base
        pos = self._seek_base + (time.monotonic() - self._t0)
        if self.duracao > 0:
            pos = min(pos, self.duracao)
        return pos

    # ---------------- controle ----------------
    def tocar(self, caminho: str, start: float = 0.0):
        """Carrega e toca `caminho` a partir de `start` segundos."""
        self.parar()
        pygame.mixer.music.load(caminho)
        pygame.mixer.music.set_volume(self.volume)
        pygame.mixer.music.play(loops=0, start=max(0.0, start))
        self.caminho = caminho
        self.duracao = self._duracao_arquivo(caminho)
        self._seek_base = max(0.0, start)
        self._t0 = time.monotonic()
        self._pausado = False

    def pausar(self):
        if self._t0 is not None and not self._pausado:
            self._seek_base = self.posicao()
            self._t0 = None
            self._pausado = True
            try:
                pygame.mixer.music.pause()
            except Exception:
                pass

    def retomar(self):
        if self._pausado:
            self._pausado = False
            self._t0 = time.monotonic()
            try:
                pygame.mixer.music.unpause()
            except Exception:
                if self.caminho:
                    self.tocar(self.caminho, self._seek_base)

    def parar(self, zerar: bool = True):
        try:
            if pygame.mixer.music.get_busy():
                pygame.mixer.music.stop()
        except Exception:
            pass
        self._t0 = None
        self._pausado = False
        if zerar:
            self._seek_base = 0.0
            self.caminho = None
            self.duracao = 0.0

    def seek(self, segundos: float):
        """Relança a reprodução a partir de `segundos` (seek real)."""
        if not self.caminho:
            return
        seg = max(0.0, float(segundos))
        if self.duracao > 0:
            seg = min(seg, max(0.0, self.duracao - 0.05))
        self.tocar(self.caminho, start=seg)

    def set_volume(self, v: float):
        self.volume = max(0.0, min(1.0, v))
        try:
            pygame.mixer.music.set_volume(self.volume)
        except Exception:
            pass

    # ---------------- interno ----------------
    @staticmethod
    def _duracao_arquivo(caminho: str) -> float:
        """Duração em segundos; 0.0 se não conseguir calcular (ex.: mp3)."""
        try:
            import wave
            with wave.open(caminho, "rb") as wf:
                sr = wf.getframerate()
                return wf.getnframes() / sr if sr else 0.0
        except Exception:
            return 0.0