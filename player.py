# -*- coding: utf-8 -*-
"""
Player de áudio multi-stem ao vivo (pygame).

Arquitetura de sincronia (sessão 15e): TODOS os stems ativos são somados
em um único buffer numpy e reproduzidos como UM ÚNICO canal SDL. Isso
garante sincronia amostra-a-amostra entre os instrumentos.

Motivo: com cada stem em um canal SDL separado, o SDL inicia cada canal em
ciclos de buffer diferentes (2048 amostras ≈ 23-46 ms), produzindo um
"flam" perceptível entre os instrumentos — piorava a cada marcar/desmarcar.
Com buffer único, é fisicamente impossível um stem sair na frente do outro.

Mudo/volume por stem = ganho aplicado na soma (Player.recarregar_mix()
reconstrói o buffer). Volume mestre é aplicado direto no canal (pygame).
A posição é um relógio próprio (time.monotonic) => seek REAL.
"""
import time

import numpy as np
import pygame

MAX_STEMS = 6  # htdemucs_6s gera 6 stems


class Player:
    """Toca um conjunto de stems como UM mix único (sync perfeita entre eles)."""

    def __init__(self):
        pygame.mixer.init(frequency=44100, size=-16, channels=1, buffer=2048)
        try:
            pygame.mixer.set_num_channels(MAX_STEMS + 2)
        except Exception:
            pass
        self._amostras: list = []      # np.ndarray int16 por stem
        self.mudos: list[bool] = []   # True = stem desmarcado (silencioso)
        self._vols_stem: list[float] = []  # volume individual por stem (0..1)
        self.sr: int = 44100
        self.duracao: float = 0.0
        self.volume: float = 0.8       # volume mestre
        self._seek_base: float = 0.0
        self._t0: float | None = None
        self._pausado: bool = False
        self._som_atual = None          # Sound único (mix) em reprodução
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
        self.mudos = []
        self._vols_stem = []
        self._som_atual = None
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

    # ---------------- mix único (sincronia) ----------------
    def _montar_mix(self, i0: int):
        """Soma os stems audíveis (com seus ganhos) a partir da amostra i0.

        Retorna bytes no formato do mixer, ou None se nada audível."""
        n_max = 0
        for i, pcm in enumerate(self._amostras):
            if self.mudos[i] or self._vols_stem[i] <= 0.0:
                continue
            n = len(pcm) - i0
            if n > n_max:
                n_max = n
        if n_max <= 0:
            return None
        acc = np.zeros(n_max, dtype=np.float32)
        for i, pcm in enumerate(self._amostras):
            if self.mudos[i] or self._vols_stem[i] <= 0.0:
                continue
            rec = pcm[i0:i0 + n_max]
            # Normaliza int16 -> float (-1..1) ANTES de somar, senao o clip
            # em +/-1.0 esmaga tudo (valores int16 vao a +/-32767).
            acc[:len(rec)] += (rec.astype(np.float32) / 32767.0) * self._vols_stem[i]
        np.clip(acc, -1.0, 1.0, out=acc)
        return self._para_formato_mixer((acc * 32767.0).astype(np.int16))

    def _relancar(self, pos: float):
        """Reconstrói o buffer único a partir de `pos` e toca."""
        self._parar_sons()
        dados = self._montar_mix(int(pos * self.sr))
        if dados is not None:
            try:
                snd = pygame.mixer.Sound(buffer=dados)
                snd.set_volume(self.volume)
                snd.play(loops=0)
                self._som_atual = snd
            except Exception:
                self._som_atual = None
        else:
            self._som_atual = None
        self._seek_base = pos
        self._t0 = time.monotonic()
        self._pausado = False

    def recarregar_mix(self):
        """Aplica mudanças de mudo/volume AO VIVO: reconstrói o buffer único
        a partir da posição atual. Chamado pelo app (coalescido via after)."""
        if self._t0 is None and not self._pausado:
            return  # parado: o estado já está registrado; valerá no próximo iniciar
        self._relancar(self.posicao())

    # ---------------- controle ----------------
    def iniciar(self, start: float = 0.0):
        """Toca o mix a partir de `start` (buffer único => sync perfeita)."""
        if not self._amostras:
            return
        start = max(0.0, float(start))
        if self.duracao > 0:
            start = min(start, max(0.0, self.duracao - 0.05))
        self._relancar(start)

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
            try:
                pygame.mixer.unpause()
            except Exception:
                pass
            # Reconstrói o mix a partir da posição pausada (mudanças de
            # mudo/volume feitas durante a pausa passam a valer aqui).
            self._relancar(self._seek_base)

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
        self._som_atual = None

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

    # ---------------- volumes ----------------
    def alternar_stem(self, indice: int, audivel: bool):
        """Marca/desmarca um stem. Só registra o estado; a reconstrução do
        buffer único ao vivo é feita pelo app via recarregar_mix() (coalescido)."""
        if indice < 0 or indice >= len(self._amostras):
            return
        novo_mudo = not audivel
        if self.mudos[indice] == novo_mudo:
            return
        self.mudos[indice] = novo_mudo

    def _vol_efetivo(self, i: int) -> float:
        """Volume aplicado ao canal i = mestre * individual (0..1)."""
        if i < 0 or i >= len(self._vols_stem):
            return self.volume
        return max(0.0, min(1.0, self.volume * self._vols_stem[i]))

    def set_volume(self, v: float):
        """Volume MESTRE: escala o canal direto (grátis, sem rebuild)."""
        self.volume = max(0.0, min(1.0, v))
        if self._som_atual is not None:
            try:
                self._som_atual.set_volume(self.volume)
            except Exception:
                pass

    def set_volume_stem(self, i: int, v: float):
        """Volume INDIVIDUAL de um stem (0..1). Só registra o estado; o app
        chama recarregar_mix() (coalescido) para aplicar ao vivo."""
        if i < 0 or i >= len(self._vols_stem):
            return
        self._vols_stem[i] = max(0.0, min(1.0, v))