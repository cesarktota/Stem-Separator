# -*- coding: utf-8 -*-
"""
Player de áudio multi-stem (pygame) com seleção em tempo real.

Toca vários arquivos WAV simultaneamente (um por stem). Marcar/desmarcar
um stem não pausa a música: o canal correspondente é ligado/desligado ao
vivo. A posição é calculada com um relógio próprio (time.monotonic).
"""
import os
import time

import pygame

MAX_STEMS = 6  # htdemucs_6s gera 6 stems; pygame padrão tem 8 canais


class Player:
    """Toca um conjunto de stems simultaneamente, com mute por stem ao vivo."""

    def __init__(self):
        pygame.mixer.init(frequency=44100, size=-16, channels=2, buffer=2048)
        try:
            pygame.mixer.set_num_channels(MAX_STEMS + 2)
        except Exception:
            pass
        self.sons: list = []            # pygame.mixer.Sound por stem
        self.mudos: list[bool] = []    # True = stem desmarcado (silencioso)
        self.duracao: float = 0.0
        self.volume: float = 0.8
        self._seek_base: float = 0.0   # posição (s) onde a reprodução começou
        self._t0: float | None = None  # monotonic do início da reprodução
        self._pausado: bool = False

    # ---------------- estado ----------------
    @property
    def tocando(self) -> bool:
        return self._t0 is not None and not self._pausado

    @property
    def pausado(self) -> bool:
        return self._t0 is None and self._pausado

    @property
    def ativo(self) -> bool:
        """Há stems carregados (tocando, pausado ou parado no meio)."""
        return len(self.sons) > 0

    @property
    def algum_ativo(self) -> bool:
        """Há ao menos um stem não marcado (audível)."""
        return any(not m for m in self.mudos)

    def posicao(self) -> float:
        """Posição atual em segundos (clampada à duração, se conhecida)."""
        if self._t0 is None:
            if self._pausado:
                return self._seek_base
            return min(self._seek_base, self.duracao) if self.duracao else self._seek_base
        if self._pausado:
            return self._seek_base
        pos = self._seek_base + (time.monotonic() - self._t0)
        if self.duracao > 0:
            pos = min(pos, self.duracao)
        return pos

    # ---------------- conteúdo ----------------
    def set_stems(self, caminhos: list):
        """Carrega os stems (WAV) para reprodução ao vivo. Substitui os anteriores."""
        self.parar()
        self.sons = []
        self.mudos = []
        self.duracao = 0.0
        for c in caminhos:
            try:
                s = pygame.mixer.Sound(c)
                s.set_volume(self.volume)
                self.sons.append(s)
                self.mudos.append(False)  # padrão: todos marcados (audíveis)
                d = self._duracao_arquivo(c)
                if d > self.duracao:
                    self.duracao = d
            except Exception:
                pass  # stem que falhar é ignorado

    # ---------------- controle ----------------
    def iniciar(self, start: float = 0.0):
        """Toca todos os stems marcados simultaneamente, a partir de `start`."""
        self._parar_sons()
        if not self.sons:
            return
        start = max(0.0, float(start))
        if self.duracao > 0:
            start = min(start, max(0.0, self.duracao - 0.05))
        for i, s in enumerate(self.sons):
            if not self.mudos[i]:
                try:
                    s.play(loops=0, start=start)
                except TypeError:
                    s.play()  # pygame antigo sem start
        self._seek_base = start
        self._t0 = time.monotonic()
        self._pausado = False

    def pausar(self):
        if self._t0 is not None and not self._pausado:
            self._seek_base = self.posicao()
            self._t0 = None
            self._pausado = True
            try:
                pygame.mixer.pause()
            except Exception:
                pass

    def retomar(self):
        if self._pausado:
            self._pausado = False
            self._t0 = time.monotonic()
            try:
                pygame.mixer.unpause()
            except Exception:
                self.iniciar(self._seek_base)

    def parar(self):
        """Para tudo e volta ao início (mantém os stems carregados)."""
        self._parar_sons()
        self._t0 = None
        self._pausado = False
        self._seek_base = 0.0

    def _parar_sons(self):
        try:
            pygame.mixer.stop()
        except Exception:
            pass

    def seek(self, segundos: float):
        """Relança a reprodução a partir de `segundos` (seek real)."""
        if not self.sons:
            return
        self.iniciar(float(segundos))

    def som_ativo(self) -> bool:
        """True se algum canal ainda está de fato tocando (pygame)."""
        try:
            return bool(pygame.mixer.get_busy())
        except Exception:
            return False

    def congelar_fim(self):
        """Chamado quando a reprodução termina sozinha: congela no fim."""
        self._seek_base = self.duracao
        self._t0 = None
        self._pausado = False

    def alternar_stem(self, indice: int, audivel: bool):
        """Liga/desliga um stem AO VIVO, sem pausar a música."""
        if indice < 0 or indice >= len(self.sons):
            return
        novo_mudo = not audivel
        if self.mudos[indice] == novo_mudo:
            return  # estado não mudou: evita religar canal duplicado
        self.mudos[indice] = novo_mudo
        if self._t0 is None and not self._pausado:
            return  # parado: nada a fazer (o estado fica registrado em mudos)
        if audivel:
            # religa o stem a partir da posição atual (corte suave)
            try:
                self.sons[indice].play(loops=0, start=self.posicao())
            except TypeError:
                self.sons[indice].play()
        else:
            try:
                self.sons[indice].stop()
            except Exception:
                pass

    def set_volume(self, v: float):
        self.volume = max(0.0, min(1.0, v))
        for s in self.sons:
            try:
                s.set_volume(self.volume)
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
                if sr <= 0:
                    return 0.0
                return wf.getnframes() / float(sr)
        except Exception:
            return 0.0