# -*- coding: utf-8 -*-
"""
Player de áudio multi-stem ao vivo (pygame).

Arquitetura de sincronia + controle ao vivo (sessão 15f):
- Cada stem é um canal SDL próprio. Todos os canais são CRIADOS antes de tocar
  e INICIADOS num único loop fechado => nascem juntos e andam juntos (sync).
- Mudo (desmarcar) = set_volume(0) no canal — o canal CONTINUA tocando, nada é
  reiniciado. Volume por stem = set_volume ao vivo. ==> zero pausas/clicks.
- A posição é um relógio próprio (time.monotonic) => seek REAL.

Por que não somar tudo num buffer único (como na 15e)? Porque nesse modelo
mudar o volume de um stem exigia reconstruir o buffer inteiro e reiniciar o
canal SDL — isso causava uma micro-pausa a cada mudança (o slider do volume
virava uma pausa várias vezes por segundo). Canais separados com set_volume
dão o mesmo mix (o SDL soma os canais) com controle ao vivo e sem pausas.
"""
import threading
import time

import numpy as np
import pygame

MAX_STEMS = 6  # htdemucs_6s gera 6 stems

# Equalizador: 5 bandas (centros em Hz, estilo oitavas ISO)
BANDAS_EQ_HZ = [60, 230, 910, 3600, 14000]


def curva_eq(ganhos_db, sr, f, z=None, largura_oitavas=1.0):
    """Wrapper de compatibilidade: avalia a curva de EQ nas frequências `f` (Hz)."""
    f = np.asarray(f, dtype=np.float64)
    w = 2.0 * np.pi * f / sr
    return curva_eq_em_w(ganhos_db, w, largura_oitavas)


def curva_eq_em_w(ganhos_db, w, largura_oitavas=1.0):
    """Magnitude (linear) de 5 filtros peaking RBJ avaliada no eixo w=2πf/sr.

    `w` é o vetor de frequências angulares (2π·f/sr). Ganho 0 dB => 1 (flat).
    Sem scipy: numpy puro, exe não cresce."""
    mag = np.ones(len(w), dtype=np.float64)
    z = np.exp(-1j * w)
    z2 = z * z
    for f0, g in zip(BANDAS_EQ_HZ, ganhos_db):
        if abs(g) < 1e-3:
            continue
        A = 10.0 ** (g / 40.0)
        w0 = 2.0 * np.pi * f0 / 44100.0  # w0 = 2π·f0/sr (radianos de amostra)
        s = np.sin(w0)
        alpha = s * np.sinh((np.log(2.0) / 2.0) * largura_oitavas * w0 / s)
        b0 = 1.0 + alpha * A
        b1 = -2.0 * np.cos(w0)
        b2 = 1.0 - alpha * A
        a0 = 1.0 + alpha / A
        a1 = -2.0 * np.cos(w0)
        a2 = 1.0 - alpha / A
        num = b0 + b1 * z + b2 * z2
        den = a0 + a1 * z + a2 * z2
        mag *= np.abs(num) / np.abs(den)
    return mag


def _wsola(x: np.ndarray, rate: float) -> np.ndarray:
    """Time-stretch WSOLA em numpy puro: muda a DURAÇÃO sem mudar o pitch.

    `rate` > 1 => mais rápido (saída mais curta); rate < 1 => mais lento.
    Algoritmo: frames de N amostras com janela Hann; cada frame de saída usa
    hop fixo N/2 (domínio de saída => overlap 50% => reconstrução suave);
    a posição de entrada de cada frame é procurada em ±W amostras maximizando
    a correlação com o frame aceito anterior (continuidade de fase). Sem
    scipy/librosa: o exe não cresce. Memória: loop por frame (FFT pequena),
    acumuladores float32 => nada de matriz gigante de frames."""
    x = np.asarray(x, dtype=np.float32)
    n = len(x)
    if n == 0:
        return x
    if abs(rate - 1.0) < 1e-4:
        return x
    N = 2048
    W = N // 4                 # busca de continuidade ±N/4
    A = N // 2                 # hop de saída (overlap 50%)
    P = W + N                 # padding p/ frames iniciais/tails
    xp = np.concatenate([np.zeros(P, np.float32), x,
                         np.zeros(P + N, np.float32)])
    L_out = max(1, int(round(n / rate)))
    K = int(np.ceil((L_out + 2 * N) / A)) + 1
    w = np.hanning(N + 1)[:-1].astype(np.float64)   # Hann periódica
    # out precisa acomodar o último frame: posição (K-1)*A + N amostras.
    out = np.zeros(K * A + N, np.float32)
    wsum = np.zeros(K * A + N, np.float32)
    M = 1 << int(np.ceil(np.log2(2 * W + N + 1)))
    ref_prev = None
    lim = len(xp) - N
    for k in range(K):
        o = k * A                                  # posição na saída
        p = P + int(round(o * rate))                # centro na entrada
        base = p if p < lim else lim
        if base < 0:
            base = 0
        # Busca de continuidade: correlação com o frame aceito anterior.
        if ref_prev is None:
            d = 0
        else:
            c = xp[base - W: base + W + N].astype(np.float64)
            C = np.fft.rfft(c, M)
            R = np.fft.rfft(ref_prev, M)
            corr = np.fft.irfft(C * np.conj(R), M)[: 2 * W + 1]
            d = int(np.argmax(corr)) - W
        base = base + d
        if base < 0:
            base = 0
        elif base > lim:
            base = lim
        seg = xp[base: base + N].astype(np.float64)
        out[o: o + N] += (w * seg).astype(np.float32)
        wsum[o: o + N] += w.astype(np.float32)
        ref_prev = seg.astype(np.float32)
    res = out[:L_out]
    ws = wsum[:L_out]
    return res / np.maximum(ws, 0.01)


def _resample_lin(pcm: np.ndarray, ratio: float) -> np.ndarray:
    """Reamostra por interpolação linear (estilo fita): muda pitch+velocidade
    JUNTOS. ratio>1 => mais curto e mais agudo. Usado pelo pitch (semitons)."""
    if abs(ratio - 1.0) < 1e-4:
        return np.asarray(pcm, dtype=np.float32)
    n = len(pcm)
    if n == 0:
        return np.asarray(pcm, dtype=np.float32)
    idx = np.clip(np.arange(0, n, ratio, dtype=np.float32), 0, n - 1)
    return np.interp(idx, np.arange(n, dtype=np.float32),
                     np.asarray(pcm, dtype=np.float32)).astype(np.float32)


class Player:
    """Toca um conjunto de stems em canais SDL separados (sync + volume ao vivo)."""

    def __init__(self):
        pygame.mixer.init(frequency=44100, size=-16, channels=1, buffer=2048)
        try:
            pygame.mixer.set_num_channels(MAX_STEMS + 2)
        except Exception:
            pass
        self._amostras: list = []      # np.ndarray int16 por stem (com EQ aplicado)
        self._amostras_orig: list = []  # np.ndarray int16 por stem (SEM EQ — fonte)
        self._eq_db: list[float] = [0.0] * len(BANDAS_EQ_HZ)
        self._espectros_orig: list = []  # cache rfft(int16->float32) por stem
        self._eq_cache_n = 0               # tamanho da FFT cacheada
        self._eq_w = None                  # eixo angular 2πf/sr cacheado
        self._eq_z = None                  # exp(-jw) cacheado
        self._eq_lock = threading.Lock()
        self._eq_pronto: list | None = None    # resultado p/ o tick aplicar
        self._eq_worker_ativo = False
        # Token de mudança de estado (iniciar/pausar/retomar/parar/velocidade):
        # o metrônomo compara com o valor anterior para saber a hora de
        # re-ancorar o grade de batidas (sync com a música).
        self._versao_sync: int = 0
        self.mudos: list[bool] = []   # True = stem desmarcado (volume 0)
        self._vols_stem: list[float] = []  # volume individual por stem (0..1)
        self._sons: list = []          # pygame.mixer.Sound por stem (ou None)
        self.sr: int = 44100
        self.duracao: float = 0.0
        self.volume: float = 0.8       # volume mestre
        self._ratio: float = 1.0       # velocidade (1.0 = normal; 2.0 = dobro)
        self._pitch_alvo: float = 0.0  # deslocamento de tom (semitons)
        self._vel_alvo: float = 1.0    # alvo de velocidade p/ o worker
        self._ganhos_alvo: list = [0.0] * len(BANDAS_EQ_HZ)
        self._pendente: tuple | None = None  # (ganhos, v, s) aguardando worker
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
        pos = self._seek_base + (time.monotonic() - self._t0) * self._ratio
        if self.duracao > 0:
            pos = min(pos, self.duracao)
        return pos

    # ---------------- conteúdo ----------------
    def set_stems(self, caminhos: list):
        """Carrega os stems (WAV) para reprodução ao vivo. Substitui os anteriores."""
        self.parar()
        self._amostras = []
        self._amostras_orig = []
        self._espectros_orig = []
        self._eq_db = [0.0] * len(BANDAS_EQ_HZ)
        self._eq_cache_n = 0
        self._eq_w = None
        self._eq_z = None
        self._eq_pronto = None
        self._ratio = 1.0
        self._vel_alvo = 1.0
        self._pitch_alvo = 0.0
        self._ganhos_alvo = [0.0] * len(BANDAS_EQ_HZ)
        self._pendente = None
        self.mudos = []
        self._vols_stem = []
        self._sons = []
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
                self._amostras_orig.append(pcm)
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

    # ---------------- volumes (ao vivo, sem reiniciar nada) ----------------
    def _vol_efetivo(self, i: int) -> float:
        """Volume aplicado ao canal i = mestre * individual (0..1)."""
        if i < 0 or i >= len(self._vols_stem):
            return self.volume
        if self.mudos[i]:
            return 0.0
        return max(0.0, min(1.0, self.volume * self._vols_stem[i]))

    def set_volume(self, v: float):
        """Volume MESTRE: escala todos os canais ao vivo (sem reiniciar)."""
        self.volume = max(0.0, min(1.0, v))
        for i in range(len(self._sons)):
            snd = self._sons[i]
            if snd is not None:
                try:
                    snd.set_volume(self._vol_efetivo(i))
                except Exception:
                    pass

    def set_volume_stem(self, i: int, v: float):
        """Volume INDIVIDUAL de um stem (0..1), AO VIVO (sem pausas)."""
        if i < 0 or i >= len(self._vols_stem):
            return
        self._vols_stem[i] = max(0.0, min(1.0, v))
        snd = self._sons[i] if i < len(self._sons) else None
        if snd is not None:
            try:
                snd.set_volume(self._vol_efetivo(i))
            except Exception:
                pass

    def alternar_stem(self, indice: int, audivel: bool):
        """Liga/desliga um stem AO VIVO ajustando apenas o volume do canal
        (o canal continua tocando — nada é reiniciado, sem pausa/click)."""
        if indice < 0 or indice >= len(self._amostras):
            return
        novo_mudo = not audivel
        if self.mudos[indice] == novo_mudo:
            return
        self.mudos[indice] = novo_mudo
        snd = self._sons[indice] if indice < len(self._sons) else None
        if snd is not None:
            try:
                snd.set_volume(self._vol_efetivo(indice))
            except Exception:
                pass

    # ---------------- equalizador (5 bandas) ----------------
    def _eixo_eq(self, n: int):
        """Cache do eixo angular w=2πf/sr e de z=exp(-jw) (1x por tamanho de FFT)."""
        if self._eq_w is None or self._eq_cache_n != n:
            f = np.fft.rfftfreq(n, d=1.0 / self.sr)
            self._eq_w = 2.0 * np.pi * f / self.sr
            self._eq_z = np.exp(-1j * self._eq_w)
            self._eq_cache_n = n
        return self._eq_w, self._eq_z

    def _garantir_espectro(self, i: int, n: int):
        """Cache do espectro rfft do stem original (calculado 1x por faixa)."""
        while len(self._espectros_orig) <= i:
            self._espectros_orig.append(None)
        if self._espectros_orig[i] is None and n > 0:
            x = self._amostras_orig[i].astype(np.float32)
            self._espectros_orig[i] = np.fft.rfft(x)

    def _eq_arr(self, i: int, ganhos, z=None):
        """Filtra o stem i no domínio da frequência: rfft(orig) * curva -> irfft."""
        pcm = self._amostras_orig[i]
        n = len(pcm)
        if n == 0:
            return pcm
        self._garantir_espectro(i, n)
        X = self._espectros_orig[i]
        w, _z = self._eixo_eq(n)
        mag = curva_eq_em_w(ganhos, w)
        Xeq = X * mag.astype(np.complex64)
        y = np.fft.irfft(Xeq, n=n)
        return (np.clip(y / 32768.0, -1.0, 1.0) * 32767.0).astype(np.int16)

    def aplicar_eq(self, ganhos_db):
        """Aplica equalização de 5 bandas (ganho dB por banda) a TODOS os stems
        (caminho síncrono — usado por testes). Se estiver tocando, relança os
        canais do ponto atual (todos juntos => sync)."""
        ganhos = [max(-24.0, min(24.0, float(g))) for g in ganhos_db]
        if len(ganhos) != len(BANDAS_EQ_HZ):
            return
        if all(abs(g - e) < 1e-6 for g, e in zip(ganhos, self._eq_db)):
            return
        self._eq_db = ganhos
        flat = all(abs(g) < 1e-3 for g in ganhos)
        if flat:
            self._amostras = list(self._amostras_orig)
        else:
            self._amostras = [self._eq_arr(i, ganhos) for i in range(len(self._amostras_orig))]
        if self._t0 is not None:
            self.iniciar(self.posicao())

    # --- caminho assíncrono (UI nunca trava) ---
    def solicitar_eq(self, ganhos_db):
        """Agenda equalização em thread de fundo (a UI não trava). O resultado
        chega em `eq_pronto` e o tick do app aplica via `aplicar_resultado_eq`.
        O mesmo worker também regenera velocidade/pitch (WSOLA)."""
        ganhos = [max(-24.0, min(24.0, float(g))) for g in ganhos_db]
        if len(ganhos) != len(BANDAS_EQ_HZ):
            return
        with self._eq_lock:
            self._ganhos_alvo = list(ganhos)
        self._agendar_processamento()

    def _filtrar_stems(self, g):
        """Filtra todos os stems com a curva de EQ dada.

        Paralelo entre stems (ThreadPoolExecutor): o FFT do numpy libera parte
        do GIL, o que dá ~1,5x em CPUs multicore — reduz a latência de aplicar
        o EQ (>2s p/ ~1s numa faixa de 4 min com 6 stems). A curva depende só
        de (ganhos, n): calcula 1x por tamanho de FFT e reaproveita entre os
        stems (todos da mesma faixa => mesmo n)."""
        mags: dict = {}

        def filtrar_um(i: int):
            pcm = self._amostras_orig[i]
            n = len(pcm)
            if n == 0:
                return pcm
            self._garantir_espectro(i, n)
            X = self._espectros_orig[i]
            if n not in mags:
                w = 2.0 * np.pi * np.fft.rfftfreq(n, d=1.0 / self.sr) / self.sr
                mags[n] = curva_eq_em_w(g, w).astype(np.complex64)
            Xeq = X * mags[n]
            y = np.fft.irfft(Xeq, n=n)
            return (np.clip(y / 32768.0, -1.0, 1.0) * 32767.0).astype(np.int16)

        n_stems = len(self._amostras_orig)
        if n_stems <= 1:
            return [filtrar_um(0)] if n_stems == 1 else []
        try:
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=min(6, n_stems)) as ex:
                return list(ex.map(filtrar_um, range(n_stems)))
        except Exception:
            return [filtrar_um(i) for i in range(n_stems)]

    @property
    def eq_resultado_pendente(self):
        """Resultado pronto (lista de arrays) ou None — consumido pelo tick."""
        r = self._eq_pronto
        if r is None:
            return None
        self._eq_pronto = None
        return r

    def aplicar_resultado_eq(self, novas_amostras, ganhos):
        """Aplica (no thread principal) o resultado do worker: troca amostras e
        relança os canais do ponto atual se estiver tocando (sync)."""
        self._amostras = novas_amostras
        self._eq_db = [max(-24.0, min(24.0, float(g))) for g in ganhos]
        if self._t0 is not None:
            self.iniciar(self.posicao())

    @property
    def eq_ativo(self) -> bool:
        return any(abs(g) >= 1e-3 for g in self._eq_db)

    # ---------------- velocidade / pitch ----------------
    def _reamostrar(self, pcm, ratio: float):
        """Compatibilidade: reamostra por interpolação linear (fita)."""
        return _resample_lin(pcm, ratio)

    def set_velocidade(self, ratio: float):
        """Velocidade da reprodução (1.0 = normal). O RELÓGIO (posição) muda na
        hora; o buffer time-stretch (WSOLA, sem alterar pitch) é regenerado em
        thread de fundo e aplicado pelo tick (sync entre stems mantido)."""
        ratio = max(0.25, min(4.0, float(ratio)))
        if abs(ratio - self._ratio) < 1e-6:
            return
        self._ratio = ratio
        self._vel_alvo = ratio
        self._versao_sync += 1
        self._agendar_processamento()

    def set_pitch(self, semitons: float):
        """Deslocamento de TOM independente da velocidade: +/- semitons.
        Implementação: resample(r) transpõe (e muda duração) e WSOLA(1/r)
        devolve a duração original => pitch muda, velocidade NÃO."""
        semitons = max(-24.0, min(24.0, float(semitons)))
        if abs(semitons - self._pitch_alvo) < 1e-6:
            return
        self._pitch_alvo = semitons
        self._versao_sync += 1
        self._agendar_processamento()

    @property
    def velocidade(self) -> float:
        return self._ratio

    @property
    def pitch(self) -> float:
        return self._pitch_alvo

    def _processar_tempo(self, pcm, v: float, s: float):
        """Cadena de tempo de UM stem: pitch (semitons) + velocidade (WSOLA).
        Entrada int16 => saída int16. Caminho identity quando v=1 e s=0."""
        pcm = np.asarray(pcm)
        if len(pcm) == 0:
            return pcm
        r = 2.0 ** (float(s) / 12.0)
        precisa = abs(r - 1.0) > 1e-4 or abs(float(v) - 1.0) > 1e-4
        if not precisa:
            return pcm
        x = pcm.astype(np.float32) / 32767.0
        if abs(r - 1.0) > 1e-4:
            x = _resample_lin(x, r)
        rate = float(v) / r
        if abs(rate - 1.0) > 1e-4:
            x = _wsola(x, rate)
        x = np.asarray(x, dtype=np.float32)
        if len(x) == 0:
            return pcm
        return (np.clip(x, -1.0, 1.0) * 32767.0).astype(np.int16)

    def _agendar_processamento(self):
        """Empilha o alvo atual (EQ+velocidade+pitch) e garante um worker."""
        with self._eq_lock:
            self._pendente = (list(self._ganhos_alvo), self._vel_alvo,
                              self._pitch_alvo)
            if not self._eq_worker_ativo:
                self._eq_worker_ativo = True
                threading.Thread(target=self._worker_proc, daemon=True).start()

    def _worker_proc(self):
        try:
            while True:
                with self._eq_lock:
                    g = self._pendente
                    self._pendente = None
                if g is None:
                    break
                ganhos, v, s = g
                flat = all(abs(x) < 1e-3 for x in ganhos)
                base = list(self._amostras_orig)
                if not flat:
                    base = self._filtrar_stems(ganhos)
                # WSOLA é o passo caro: paraleliza entre stems (2 workers).
                n_st = len(base)
                if n_st > 1:
                    try:
                        from concurrent.futures import ThreadPoolExecutor
                        with ThreadPoolExecutor(max_workers=2) as ex:
                            proc = list(ex.map(
                                lambda p: self._processar_tempo(p, v, s), base))
                    except Exception:
                        proc = [self._processar_tempo(p, v, s) for p in base]
                else:
                    proc = [self._processar_tempo(p, v, s) for p in base]
                self._eq_pronto = proc
        finally:
            with self._eq_lock:
                self._eq_worker_ativo = False
                # Se chegou pendência exatamente durante o encerramento,
                # religa o worker (não perde o pedido).
                if self._pendente is not None:
                    self._eq_worker_ativo = True
                    threading.Thread(target=self._worker_proc, daemon=True).start()

    def nivel_rms(self, i: int, pos_seg: float, janela: float = 0.08) -> float:
        """RMS (0..1) do stem i em torno de pos_seg — usado pelos LEDs de
        atividade. Janela padrão ~80ms; threshold de sensibilidade fica no app."""
        try:
            pcm = self._amostras[i]
        except IndexError:
            return 0.0
        if len(pcm) == 0 or self.sr <= 0:
            return 0.0
        # pos_seg é tempo DA MÚSICA; o buffer tocado está na velocidade _ratio
        # => índice no buffer = pos_seg * sr / _ratio.
        centro = int(pos_seg * self.sr / max(self._ratio, 1e-6))
        meia = max(1, int(janela * self.sr / 2))
        a = max(0, centro - meia)
        b = min(len(pcm), centro + meia)
        if b <= a:
            return 0.0
        x = pcm[a:b].astype(np.float32) / 32768.0
        return float(np.sqrt(np.mean(x * x)))

    # ---------------- controle ----------------
    def iniciar(self, start: float = 0.0):
        """Cria os canais de todos os stems e os inicia JUNTOS (loop fechado =>
        todos nascem no mesmo ciclo SDL => sync)."""
        self._parar_sons()
        if not self._amostras:
            return
        start = max(0.0, float(start))
        if self.duracao > 0:
            start = min(start, max(0.0, self.duracao - 0.05))
        # Com velocidade != 1, os dados são reamostrados; o offset no buffer
        # reamostrado é start*sr/ratio (res[j] = original[j*ratio]).
        i0 = int(start * self.sr / self._ratio) if self._ratio > 0 else 0
        novos = [None] * len(self._amostras)
        # 1) CRIA todos os Sounds primeiro (parte cara: copia buffers).
        # OBS: os buffers em _amostras JÁ vêm time-stretchados (velocidade/pitch
        # aplicados pelo worker) => aqui NÃO se reamostra mais nada.
        for i, pcm in enumerate(self._amostras):
            recorte = pcm[i0:]
            if len(recorte) == 0:
                continue
            try:
                snd = pygame.mixer.Sound(buffer=self._para_formato_mixer(recorte))
                snd.set_volume(self._vol_efetivo(i))
                novos[i] = snd
            except Exception:
                novos[i] = None
        self._sons = novos
        # 2) INICIA todos num único loop fechado => nascem juntos (sync)
        for snd in self._sons:
            if snd is not None:
                try:
                    snd.play(loops=0)
                except Exception:
                    pass
        self._seek_base = start
        self._t0 = time.monotonic()
        self._pausado = False
        self._versao_sync += 1

    def pausar(self):
        if self._t0 is not None and not self._pausado:
            self._seek_base = self.posicao()
            self._t0 = None
            self._pausado = True
            self._versao_sync += 1
            try:
                pygame.mixer.pause()
            except Exception:
                pass

    def retomar(self):
        if self._pausado:
            self._pausado = False
            self._t0 = time.monotonic()
            self._versao_sync += 1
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
        self._versao_sync += 1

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
        self._versao_sync += 1

    def ancora(self):
        """(time.perf_counter(), posição atual em segundos de música).

        Mapeamento para sync externo (metrônomo): o instante REAL de um tempo
        musical m é  ancora[0] + (m - ancora[1]) / velocidade."""
        return time.perf_counter(), self.posicao()

    # ---------------- metrônomo ----------------
    def criar_clique(self, freq: int):
        """Gera um pygame.mixer.Sound de clique (batida de metrônomo) na
        frequência dada, já no formato REAL do mixer (sr/canais). Sem peso
        extra: o clique é sintetizado com numpy em ~1 ms."""
        if not pygame.mixer.get_init():
            return None
        sr = self.sr if self.sr > 0 else 44100
        dur = 0.035  # 35 ms: clique seco
        n = max(1, int(sr * dur))
        t = np.arange(n, dtype=np.float64) / sr
        env = np.exp(-t * 130.0)             # decaimento rápido
        atq = np.minimum(1.0, t / 0.0008)   # ataque de 0,8 ms (sem estalo)
        x = np.sin(2.0 * np.pi * freq * t) * env * atq
        pcm = (np.clip(x, -1.0, 1.0) * 23000.0).astype(np.int16)
        try:
            return pygame.mixer.Sound(buffer=self._para_formato_mixer(pcm))
        except Exception:
            return None

    def tocar_clique(self, snd, vol: float = 0.9):
        """Toca um clique numa linha do mixer livre (força se necessário).

        O mixer tem MAX_STEMS+2 linhas e no máximo MAX_STEMS stems ocupam
        linhas => sempre sobram linhas livres para o clique (sem roubar
        nenhum canal da música)."""
        if snd is None:
            return
        try:
            snd.set_volume(max(0.0, min(1.0, vol)))
        except Exception:
            pass
        try:
            ch = pygame.mixer.find_channel(True)
            if ch is not None:
                ch.play(snd)
                return
        except Exception:
            pass
        try:
            snd.play()
        except Exception:
            pass