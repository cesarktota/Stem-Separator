# -*- coding: utf-8 -*-
"""
Player de áudio multi-stem ao vivo (pygame).

Arquitetura: cada stem fica carregado como array numpy int16 em RAM.
Para tocar a partir de uma posição X, recortamos o array a partir de X e
criamos um pygame.mixer.Sound novo. Isso dá seek REAL e religar stems em
qualquer posição sem dessincronizar — coisa que pygame 2.6.1 NÃO faz com
Sound.play(start=...) (o parâmetro start não existe em Sound, só em music).

A posição de reprodução é um relógio próprio (time.monotonic), como antes.
"""
import time

import numpy as np
import pygame

MAX_STEMS = 6  # htdemucs_6s gera 6 stems; pygame padrão tem 8 canais


class Player:
    """Toca um conjunto de stems simultaneamente, com mute por stem ao vivo."""

    def __init__(self):
        pygame.mixer.init(frequency=44100, size=-16, channels=1, buffer=2048)
        try:
            pygame.mixer.set_num_channels(MAX_STEMS + 2)
        except Exception:
            pass
        self._amostras: list = []      # np.ndarray int16 por stem
        self._sons: list = []          # pygame.mixer.Sound em reprodução (ou None)
        self.mudos: list[bool] = []   # True = stem desmarcado (silencioso)
        self._vols_stem: list[float] = []  # volume individual por stem (0..1)
        self.sr: int = 44100
        self.duracao: float = 0.0
        self.volume: float = 0.8       # volume mestre
        self._seek_base: float = 0.0
        self._t0: float | None = None
        self._pausado: bool = False
        # Formato REAL do mixer (o Windows pode ignorar channels=1 e usar 2!
        # Um buffer mono tocado num mixer estéreo vira 2x de velocidade.)
        init = pygame.mixer.get_init()
        self._mix_sr: int = init[0] if init else 44100
        self._mix_ch: int = abs(init[2]) if init else 2

    # ---------------- estado ----------------
    @property
    def tocando(self) -> bool:
        return self._t0 is not None and not self._pausado

    @property
    def pausado(self) -> bool:
        return self._t0 is None and self._pausado

    @property
    def ativo(self) -> bool:
        return len(self._amostras) > 0

    @property
    def algum_ativo(self) -> bool:
        return any(not m for m in self.mudos)

    @property
    def sons(self):
        """Compatibilidade: lista não vazia indica player carregado."""
        return self._amostras

    def posicao(self) -> float:
        """Posição atual em segundos."""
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
        self._amostras = []
        self._sons = []
        self.mudos = []
        self._vols_stem = []
        self.duracao = 0.0
        sr_ref = 44100
        for c in caminhos:
            try:
                import audio_utils
                dados, sr, _dur = audio_utils.ler_wav_mono(c)
                if len(dados) == 0:
                    continue
                sr_ref = sr or sr_ref
                pcm = (np.clip(dados, -1.0, 1.0) * 32767.0).astype(np.int16)
                self._amostras.append(pcm)
                self._sons.append(None)
                self.mudos.append(False)  # padrão: todos audíveis
                self._vols_stem.append(1.0)  # volume individual padrão: 100%
                if len(pcm) / float(sr_ref) > self.duracao:
                    self.duracao = len(pcm) / float(sr_ref)
            except Exception:
                continue
        self.sr = sr_ref
        # Se o mixer foi iniciado com outra frequência, realinha
        try:
            if pygame.mixer.get_init() and pygame.mixer.get_init()[0] != sr_ref:
                pygame.mixer.quit()
                pygame.mixer.init(frequency=sr_ref, size=-16, channels=1, buffer=2048)
                pygame.mixer.set_num_channels(MAX_STEMS + 2)
        except Exception:
            pass
        init = pygame.mixer.get_init()
        if init:
            self._mix_sr = init[0]
            self._mix_ch = abs(init[2])

    def _para_formato_mixer(self, pcm) -> bytes:
        """Converte um array int16 MONO para o formato real do mixer.

        Sem isso: buffer mono num mixer estéreo => SDL lê o dobro de
        "frames" => música 2x mais rápida; e taxa diferente => dessinc."""
        arr = np.asarray(pcm)
        if self._mix_sr != self.sr and self.sr > 0:
            n_out = int(round(len(arr) * self._mix_sr / float(self.sr)))
            if n_out > 0:
                x_old = np.arange(len(arr), dtype=np.float64)
                x_new = np.linspace(0, max(len(arr) - 1, 1), n_out)
                arr = np.interp(x_new, x_old, arr.astype(np.float64)).astype(np.int16)
            else:
                arr = arr[:0]
        if self._mix_ch == 2:
            out = np.empty(len(arr) * 2, dtype=np.int16)
            out[0::2] = arr
            out[1::2] = arr
            return out.tobytes()
        return arr.tobytes()

    # ---------------- controle ----------------
    def iniciar(self, start: float = 0.0):
        """Toca todos os stems marcados simultaneamente, a partir de `start`."""
        self._parar_sons()
        if not self._amostras:
            return
        start = max(0.0, float(start))
        if self.duracao > 0:
            start = min(start, max(0.0, self.duracao - 0.05))
        i0 = int(start * self.sr)
        for i, pcm in enumerate(self._amostras):
            if self.mudos[i]:
                continue
            recorte = pcm[i0:]
            if len(recorte) == 0:
                continue
            try:
                snd = pygame.mixer.Sound(buffer=self._para_formato_mixer(recorte))
                snd.set_volume(self._vol_efetivo(i))
                snd.play(loops=0)
                self._sons[i] = snd
            except Exception:
                self._sons[i] = None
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
        self._sons = [None] * len(self._amostras)

    def seek(self, segundos: float):
        """Relança a reprodução a partir de `segundos` (seek REAL)."""
        if not self._amostras:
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
        """Liga/desliga um stem AO VIVO a partir da posição atual (sem dessincronizar)."""
        if indice < 0 or indice >= len(self._amostras):
            return
        novo_mudo = not audivel
        if self.mudos[indice] == novo_mudo:
            return  # estado não mudou: evita canal duplicado
        self.mudos[indice] = novo_mudo
        if self._t0 is None and not self._pausado:
            return  # parado: o estado fica registrado em mudos
        if audivel:
            # religa o stem a partir da posição atual, sincronizado com os demais
            try:
                pos = self.posicao()
                i0 = int(pos * self.sr)
                pcm = self._amostras[indice]
                if i0 < len(pcm):
                    snd = pygame.mixer.Sound(buffer=self._para_formato_mixer(pcm[i0:]))
                    snd.set_volume(self._vol_efetivo(indice))  # BUG FIX: era (i), variavel inexistente -> NameError engolido pelo try/except
                    snd.play(loops=0)
                    self._sons[indice] = snd
            except Exception:
                pass
        else:
            try:
                if self._sons[indice] is not None:
                    self._sons[indice].stop()
                    self._sons[indice] = None
            except Exception:
                pass

    def _vol_efetivo(self, i: int) -> float:
        """Volume aplicado ao canal i = mestre * individual (0..1)."""
        if i < 0 or i >= len(self._vols_stem):
            return self.volume
        return max(0.0, min(1.0, self.volume * self._vols_stem[i]))

    def set_volume(self, v: float):
        """Volume MESTRE: escala todos os canais proporcionalmente."""
        self.volume = max(0.0, min(1.0, v))
        for i, snd in enumerate(self._sons):
            if snd is not None:
                try:
                    snd.set_volume(self._vol_efetivo(i))
                except Exception:
                    pass

    def set_volume_stem(self, i: int, v: float):
        """Volume INDIVIDUAL de um stem (0..1), aplicado ao vivo."""
        if i < 0 or i >= len(self._vols_stem):
            return
        self._vols_stem[i] = max(0.0, min(1.0, v))
        snd = self._sons[i] if i < len(self._sons) else None
        if snd is not None:
            try:
                snd.set_volume(self._vol_efetivo(i))
            except Exception:
                pass