# -*- coding: utf-8 -*-
"""
Stem Separator — separador de instrumentos (stems) para Windows.

Separa um arquivo de áudio (mp3, wav, flac, ogg...) em stems com o modelo
Demucs (facebookresearch/demucs) e oferece player completo com waveform
estilo Audacity, presets de mixagem e compatibilidade com CPUs/AMD.

Módulos auxiliares:
  - audio_utils.py: leitura de WAV, picos de waveform, geração de mixes
  - player.py: reprodução com seek/pause/posição
  - waveform_canvas.py: canvas da forma de onda
"""
import codecs
import ctypes
import io
import math
import os
import re
import subprocess
import sys
import threading
import contextlib
import traceback
import time
import tkinter as tk

import customtkinter as ctk

import audio_utils
from player import Player
from waveform_canvas import (WaveformArea, define_paleta, tornar_vidrado,
                             cor_vidro, cor_bg_atual)

# ----------------------------------------------------------------------
# Configuração
# ----------------------------------------------------------------------
MODELOS = {
    "HTDemucs — 4 stems (bateria, baixo, voz, outros)  [recomendado]": "htdemucs",
    "HTDemucs 6S — 6 stems (+ guitarra, piano)": "htdemucs_6s",
}

# Bandas do equalizador (rótulo na janela, frequência em Hz)
BANDAS_EQ_UI = [("60 Hz", 60), ("230 Hz", 230), ("910 Hz", 910),
                 ("3,6 kHz", 3600), ("14 kHz", 14000)]
FORMATOS_SUPORTADOS = [
    ("Arquivos de áudio", "*.mp3;*.wav;*.flac;*.ogg;*.m4a;*.aac;*.wma"),
    ("Todos os arquivos", "*.*"),
]
# Limiar de sensibilidade dos LEDs de atividade (RMS ~0,008 = ~-42 dBFS):
# abaixo disso o "som" é ruído/resíduo e o LED fica apagado.
LED_LIMIAR = 0.008
DISPOSITIVOS = ["Automático", "Somente CPU", "GPU NVIDIA (CUDA)"]

# Compassos do metrônomo (sessão 29): rótulo => (tempos por compasso,
# índices dos tempos acentuados dentro do compasso). O acento cai no tempo 1;
# em compassos compostos como 6/8 há um acento secundário no meio (tempo 4).
COMPASSOS = {
    "2/4": (2, (0,)),
    "3/4": (3, (0,)),
    "4/4": (4, (0,)),
    "5/4": (5, (0,)),
    "6/8": (6, (0, 3)),
    "7/8": (7, (0,)),
}

# Regex para extrair a porcentagem das barras de progresso do Demucs/tqdm,
# ex.: " 45%|####     | 5.3/11.7 [00:00<00:01, ...]"
_RE_PROG = re.compile(r"(\d{1,3})%")

ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")


def _ajustar_tema_claro_ctk():
    """Sessão 31: tema claro mais harmonioso, estilo apps modernos
    (fundo frio quase branco #f6f8fa, acentos azuis). Só os slots
    "claro" do tema CTk são alterados; o escuro permanece o padrão."""
    try:
        t = ctk.ThemeManager.theme
        t["CTk"]["fg_color"][0] = "#f6f8fa"              # fundo das janelas
        t["CTkFrame"]["fg_color"][0] = "#f6f8fa"        # frames/cards
        t["CTkFrame"]["top_fg_color"][0] = "#eaeef2"
        t["CTkFrame"]["border_color"][0] = "#d0d7de"
        t["CTkScrollableFrame"]["label_fg_color"][0] = "#f6f8fa"
        t["CTkSlider"]["progress_color"][0] = "#0969da"  # preenchimento azul
    except Exception:
        pass


_ajustar_tema_claro_ctk()

# ----------------------------------------------------------------------
# Drag & drop de arquivos — Win32 PURO (sem tkinterdnd2, sem dependência
# nova no exe). Cada widget do Windows tem seu próprio HWND; subclassamos o
# WNDPROC de cada um (SetWindowLongPtrW) para capturar WM_DROPFILES e
# DragAcceptFiles() habilita a aceitação de drops pela shell.
# ----------------------------------------------------------------------
_WM_DROPFILES = 0x0233
_GWLP_WNDPROC = -4
_EH_WIN = sys.platform.startswith("win")
_user32 = ctypes.windll.user32 if _EH_WIN else None
_shell32 = ctypes.windll.shell32 if _EH_WIN else None
_WNDPROC_CB = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_uint,
                                  ctypes.c_size_t, ctypes.c_size_t)
if _EH_WIN:
    _user32.SetWindowLongPtrW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p]
    _user32.SetWindowLongPtrW.restype = ctypes.c_void_p
    _user32.CallWindowProcW.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint,
                                         ctypes.c_size_t, ctypes.c_size_t]
    _user32.CallWindowProcW.restype = ctypes.c_long
    _shell32.DragAcceptFiles.argtypes = [ctypes.c_void_p, ctypes.c_bool]
    _shell32.DragQueryFileW.argtypes = [ctypes.c_void_p, ctypes.c_uint,
                                         ctypes.c_void_p, ctypes.c_uint]
    _shell32.DragQueryFileW.restype = ctypes.c_uint
    _shell32.DragFinish.argtypes = [ctypes.c_void_p]


def nome_stem_pt(nome: str) -> str:
    """Nome de exibição em PORTUGUÊS de um stem (remove o inglês do Demucs)."""
    n = (nome or "").strip().lower()
    if any(k in n for k in ("vocal", "voz", "voice")):
        return "Voz"
    if any(k in n for k in ("drum", "bateria", "perc")):
        return "Bateria"
    if any(k in n for k in ("bass", "baixo")):
        return "Baixo"
    if "guitar" in n:
        return "Guitarra"
    if "piano" in n or "tecla" in n or "key" in n:
        return "Piano"
    return "Outros"


def fmt_tempo(seg: float) -> str:
    if seg is None or seg <= 0 or seg != seg:  # None/0/NaN
        return "00:00"
    seg = int(seg)
    h, r = divmod(seg, 3600)
    m, s = divmod(r, 60)
    if h:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


def dir_base():
    """Diretório base dos dados do app (funciona congelado pelo PyInstaller)."""
    if getattr(sys, "frozen", False):
        return getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def pasta_app():
    """Pasta onde o app/exe está instalado (para a pasta 'stems' de saída)."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def pasta_saida_padrao(caminho_entrada, modelo="htdemucs"):
    """stems/<nome do arquivo original>/<modelo> dentro da pasta do próprio app.

    A subpasta por modelo evita que stems de modelos diferentes se misturem
    na mesma pasta (o que duplicava/atrofiava as categorias de voz etc.)."""
    nome = os.path.splitext(os.path.basename(caminho_entrada))[0]
    return os.path.join(pasta_app(), "stems", nome, modelo)


def configurar_pesos_embutidos():
    """Aponta o cache do torch.hub para a pasta 'pesos/' embutida no app.

    Quando os arquivos .th dos modelos já existem em
    <base>/pesos/hub/checkpoints/, o Demucs NÃO baixa nada da internet —
    isso permite que o executável rode em PCs sem conexão.
    """
    base = dir_base()
    pesos = os.path.join(base, "pesos", "hub", "checkpoints")
    if os.path.isdir(pesos):
        os.environ["TORCH_HOME"] = os.path.join(base, "pesos")
        # Evita que o demucs tente baixar do HuggingFace (criaria cache no perfil)
        os.environ.setdefault("HF_HUB_OFFLINE", "1")


configurar_pesos_embutidos()


def detectar_gpu_torch():
    """Retorna (disponivel, nome) usando torch, se importável."""
    try:
        import torch
        if torch.cuda.is_available():
            return True, torch.cuda.get_device_name(0)
        return False, None
    except Exception:
        return False, None


import atalho as _atalho_mod


# ----------------------------------------------------------------------
# Timer de alta resolução (Windows) — sessão 26:
# timeBeginPeriod(1) melhora a resolução do time.sleep() de ~15,6 ms para
# ~1 ms. Era daí o "pequeno delay" do metrônomo: sem isso, cada clique
# atrasava até um tick do sistema. Combinado com o busy-wait final em
# _met_loop, a grade fica precisa em ~1 ms.
# ----------------------------------------------------------------------
def _timer_precisao(ativar: bool, ms: int = 1):
    if not sys.platform.startswith("win"):
        return
    try:
        import ctypes
        winmm = ctypes.windll.winmm
        if ativar:
            winmm.timeBeginPeriod(ms)
        else:
            winmm.timeEndPeriod(ms)
    except Exception:
        pass


# ----------------------------------------------------------------------
# Slider vertical customizado (canvas) — Sessão 32
# O tk.Scale do Windows usa o tema nativo e IGNORA troughcolor/fg,
# fazendo os sliders do EQ sumirem no fundo. Este widget desenha tudo
# em canvas, com cores controladas pelo app.
# ----------------------------------------------------------------------
class SliderVertical(tk.Canvas):
    def __init__(self, master, from_=-12, to=12, resolution=1, length=170,
                 width=34, command=None, bg="#1a1a1a", trough_color="#3a3f4b",
                 fg_color="#3B8ED0", **kw):
        super().__init__(master, width=width, height=length, highlightthickness=0,
                         bd=0, bg=bg, **kw)
        self._from = float(from_); self._to = float(to)
        self._res = float(resolution) if resolution else 1.0
        self._cmd = command
        self._val = self._from
        self._trough_color = trough_color
        self._fg_color = fg_color
        self._bg_color = bg
        self._drag_id = None
        self.bind("<Button-1>", self._on_press)
        self.bind("<B1-Motion>", self._on_move)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<Configure>", lambda e: self._redraw())
        self._redraw()

    # -- API compatível com tk.Scale (usada pelo app) --
    def get(self):
        return self._val

    def set(self, v):
        self._val = float(v)
        self._redraw()

    def configurar_cores(self, bg=None, trough=None, fg=None):
        if bg is not None:
            self._bg_color = bg
        if trough is not None:
            self._trough_color = trough
        if fg is not None:
            self._fg_color = fg
        self.configure(bg=self._bg_color)
        self._redraw()

    # -- internals --
    def _y_para_valor(self, y):
        h = max(1, self.winfo_height())
        frac = 1.0 - (max(0, min(h - 1, y)) / max(1, h - 1))
        v = self._from + frac * (self._to - self._from)
        if self._res > 0:
            v = round(v / self._res) * self._res
        return max(self._from, min(self._to, v))

    def _valor_para_y(self, v):
        h = max(1, self.winfo_height())
        frac = (v - self._from) / max(1e-9, (self._to - self._from))
        return int(round((1.0 - frac) * (h - 1)))

    def _on_press(self, event):
        self._set_from_y(event.y)

    def _on_move(self, event):
        self._set_from_y(event.y)

    def _on_release(self, event):
        pass

    def _set_from_y(self, y):
        novo = self._y_para_valor(y)
        if novo != self._val:
            self._val = novo
            self._redraw()
            if self._cmd:
                self._cmd(self._val)

    def _redraw(self):
        try:
            self.delete("all")
            w = max(1, self.winfo_width())
            h = max(1, self.winfo_height())
            # trilho (canal) central fino
            cx = w // 2
            self.create_rectangle(cx - 2, 4, cx + 2, h - 4,
                                 fill=self._trough_color, outline="")
            # thumb (alça) na posição do valor
            y = self._valor_para_y(self._val)
            y = max(6, min(h - 6, y))
            self.create_oval(cx - 8, y - 8, cx + 8, y + 8,
                            fill=self._fg_color, outline="")
        except Exception:
            pass


# ----------------------------------------------------------------------
# Aplicação
# ----------------------------------------------------------------------
class App(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("Stem Separator — Separação de Instrumentos")
        self.geometry("1080x720")
        self.minsize(920, 600)

        try:
            self.player = Player()
        except Exception:
            self.player = None  # sem dispositivo de áudio; app ainda separa stems

        # Separação roda em PROCESSO FILHO (--separar-bg): assim o botão
        # 'Cancelar' realmente interrompe a conversão no meio do caminho.
        self._sep_proc = None
        self._sep_cancelado = False
        self._sep_gen = 0  # geração da separação (waiters obsoletos saem cedo)
        self.arquivo_entrada = ctk.StringVar(value="")
        self.pasta_saida = ctk.StringVar(value="")
        self.modelo_lbl = ctk.StringVar(value=list(MODELOS.keys())[0])
        self.dispositivo_lbl = ctk.StringVar(value=DISPOSITIVOS[0])
        self.status_var = ctk.StringVar(value="Pronto. Selecione um arquivo de áudio.")
        self.tempo_lbl = ctk.StringVar(value="00:00 / 00:00")
        self.faixa_lbl = ctk.StringVar(value="—")
        self.bpm_var = ctk.StringVar(value="BPM: —")

        # stems carregados: lista de dicts {nome, caminho, var_incluir, cat}
        self.stems: list[dict] = []
        self._todos_waves: list = []
        self._linhas_stems: list = []   # tk.Frame das linhas (re-key ao trocar tema)
        self._vel_aplicando_id = None   # debounce da velocidade
        self._vel_pendente = 1.0
        self._pitch_aplicando_id = None # debounce do pitch
        self._pitch_pendente = 0.0      # semitons
        self._capa_img = None            # PIL.Image da capa do MP3 (se houver)
        # Equalizador (janela + estado do debounce)
        self._eq_win = None
        self._eq_sliders: list = []
        self._eq_lbls: list = []
        self._eq_aplicando_id = None
        self._eq_ganhos_ult = [0.0] * 5
        # Velocidade: display de BPM efetivo (barra inferior + janela do EQ)
        self._bpm_base = 0            # BPM detectado da música atual (0 = desconhecido)
        self._eq_vel_slider = None   # controles de velocidade na janela do EQ
        self._eq_vel_txt = None
        self._eq_bpm_lbl = None
        self._eq_pitch_slider = None # controles de pitch na janela do EQ
        self._eq_pitch_txt = None
        self._eq_status_lbl = None   # feedback do EQ dentro da janela
        # Metrônomo (sempre sincronizado com o BPM da música atual)
        self._met_ativo = False
        self._met_thread = None
        self._met_bpm = 0          # BPM da música atual (0 = sem música)
        self._met_vol = 0.9
        self._met_reanc = False
        self._met_snd_norm = None
        self._met_snd_accent = None
        self._met_anc_r = 0.0
        self._met_anc_m = 0.0
        self._met_ratio = 1.0
        self._met_prox = 0
        self._met_win = None
        self._met_info_lbl = None   # "Sincronizado: BPM ≈ N" (janela do metrônomo)
        self._met_vol_lbl = None
        self._met_btn = None
        self._met_compasso = "4/4"   # rótulo do compasso (combobox, sessão 29)
        self._tema_atual = "dark"
        self._pausado_ui = False
        self._pasta_custom = False  # usuário escolheu a pasta manualmente?

        # Drag & drop Win32 (subclass de WNDPROC por widget)
        self._dnd_cb = _WNDPROC_CB(self._dnd_proc) if _EH_WIN else None
        self._old_wndprocs: dict = {}
        # Sessão 32: fila de HDROPs. O callback ctypes NÃO pode chamar Tkinter
        # (after/tk.call) de dentro do message loop do Windows — isso corrompe
        # o estado do interpretador (PyEval_RestoreThread / GIL) e fecha o app.
        # Ele apenas enfileira; o poller da main thread processa.
        self._drop_pendente: list = []
        self._montar_ui()
        self._habilitar_dropfiles(self)
        self._aplicar_icone_janela()
        threading.Thread(target=self._info_hardware, daemon=True).start()
        self.after(50, self._tick_player)
        self.after(120, self._verificar_drops)

    # ---------------- UI ----------------
    def _montar_ui(self):
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)
        self.grid_rowconfigure(3, weight=0)

        # --- Barra de menus superior ---
        menu_bar = ctk.CTkFrame(self, corner_radius=0)
        menu_bar.grid(row=0, column=0, sticky="ew")
        menu_bar.grid_columnconfigure(6, weight=1)
        ctk.CTkLabel(menu_bar, text="🎛️  Stem Separator",
                     font=ctk.CTkFont(size=17, weight="bold")).grid(
            row=0, column=0, padx=(16, 10), pady=8, sticky="w")
        ctk.CTkButton(menu_bar, text="📂  Abrir música",
                      command=self._escolher_arquivo).grid(row=0, column=1, padx=4, pady=8)
        # text_color explícito (claro/escuro): o tema padrão usa texto branco
        # fixo, que fica ilegível em botões transparentes no modo claro.
        ctk.CTkButton(menu_bar, text="⚙️  Configurações", fg_color="transparent",
                      border_width=1, text_color=("#1a1a1a", "#DCE4EE"),
                      command=self._abrir_configuracoes).grid(
            row=0, column=2, padx=4, pady=8)
        ctk.CTkButton(menu_bar, text="🎚️  Equalizador", fg_color="transparent",
                      border_width=1, text_color=("#1a1a1a", "#DCE4EE"),
                      command=self._abrir_equalizador).grid(
            row=0, column=3, padx=4, pady=8)
        ctk.CTkButton(menu_bar, text="🥁  Metrônomo", fg_color="transparent",
                      border_width=1, text_color=("#1a1a1a", "#DCE4EE"),
                      command=self._abrir_metronomo).grid(
            row=0, column=4, padx=4, pady=8)
        ctk.CTkButton(menu_bar, text="❓  Ajuda", fg_color="transparent",
                      border_width=1, text_color=("#1a1a1a", "#DCE4EE"),
                      command=self._abrir_ajuda).grid(
            row=0, column=5, padx=4, pady=8)
        self.bpm_lbl = ctk.CTkLabel(menu_bar, textvariable=self.bpm_var,
                                     text_color=("#0550ae", "#4a9eff"),
                                     font=ctk.CTkFont(weight="bold"))
        self.bpm_lbl.grid(row=0, column=7, padx=(0, 10), sticky="e")
        self.lbl_hw = ctk.CTkLabel(menu_bar, text="Hardware: …", text_color="gray")
        self.lbl_hw.grid(row=0, column=8, padx=(0, 16), sticky="e")

        # --- Linha de progresso (carregamento/separação) ---
        prog_row = ctk.CTkFrame(self, corner_radius=0, fg_color="transparent")
        prog_row.grid(row=1, column=0, sticky="ew", padx=16, pady=(6, 0))
        prog_row.grid_columnconfigure(0, weight=1)
        self.progresso = ctk.CTkProgressBar(prog_row, height=26, progress_color="#3B8ED0")
        self.progresso.set(0)
        self.progresso.grid(row=0, column=0, sticky="ew")
        # % centralizado na barra: um CTkLabel sempre desenha um retângulo de
        # fundo (o "transparent" vira a cor cinza da trilha). Então desenhamos
        # o texto DIRETO no canvas interno da barra — sem nenhum fundo.
        self._pct_id = None
        self.lbl_pct = None
        try:
            self._pct_canvas = self.progresso._canvas
            self._pct_font = ctk.CTkFont(size=14, weight="bold")
            self._pct_id = self._pct_canvas.create_text(
                0, 0, text="", fill="#ffffff", font=self._pct_font, tags=("pct_text",))
            self._pct_canvas.bind("<Configure>", self._centralizar_pct, add="+")
        except Exception:
            self._pct_id = None
        if self._pct_id is None:
            # fallback: label transparente sobre a barra
            self.lbl_pct = ctk.CTkLabel(self.progresso, text="", fg_color="transparent",
                                         text_color=("#101114", "#ffffff"),
                                         font=ctk.CTkFont(size=13, weight="bold"))
            self.lbl_pct.place(relx=0.5, rely=0.5, anchor="center")
        # Botão ENVIAR (sessão 31): abrir um arquivo (dialog ou drag&drop)
        # NÃO separa nada automaticamente — o usuário precisa confirmar com
        # "Enviar". Durante a separação o botão vira "Cancelar".
        self.btn_enviar = ctk.CTkButton(prog_row, text="🚀  Enviar", width=118,
                                         state="disabled", command=self._enviar_ou_cancelar)
        self.btn_enviar.grid(row=0, column=1, padx=(8, 0))
        self.lbl_status = ctk.CTkLabel(prog_row, textvariable=self.status_var,
                                        text_color="gray", font=ctk.CTkFont(size=11))
        self.lbl_status.grid(row=1, column=0, sticky="w", pady=(2, 0))

        # --- Área principal: stems separados (ocupa a maior parte da janela) ---
        principal = ctk.CTkFrame(self)
        principal.grid(row=2, column=0, sticky="nsew", padx=16, pady=8)
        principal.grid_columnconfigure(0, weight=1)
        principal.grid_rowconfigure(1, weight=1)

        topo = ctk.CTkFrame(principal, fg_color="transparent")
        topo.grid(row=0, column=0, sticky="ew", padx=10, pady=(10, 2))
        topo.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(topo, text="🎧  Stems separados", font=ctk.CTkFont(size=16, weight="bold")).grid(
            row=0, column=0, sticky="w")
        ctk.CTkLabel(topo, text="Marcado = audível no mix ao vivo", text_color="gray",
                     font=ctk.CTkFont(size=11)).grid(row=0, column=1, padx=10)
        ctk.CTkButton(topo, text="✅  Selecionar todos", width=140,
                      command=lambda: self._selecionar_todos(True)).grid(row=0, column=2, padx=4)
        ctk.CTkButton(topo, text="⬜  Desmarcar todos", width=140,
                      command=lambda: self._selecionar_todos(False)).grid(row=0, column=3, padx=4)

        self.frame_stems = ctk.CTkScrollableFrame(principal)
        self.frame_stems.grid(row=1, column=0, sticky="nsew", padx=10, pady=(2, 10))
        # Coluna com peso 1: faz cada linha de stem ocupar a largura TOTAL
        # (sem isso, o grid fica com a largura natural do conteúdo ~1/3 da tela).
        self.frame_stems.grid_columnconfigure(0, weight=1)
        # O "vidro" do painel: o frame rolável fica transparente (color-key),
        # então a capa ÚNICA desenhada no canvas de viewport (_parent_canvas)
        # aparece atrás de tudo: nas linhas, nas folgas e na área vazia.
        self._cv_painel = self.frame_stems._parent_canvas
        try:
            # corner_radius=0: o CTk gradeia o viewport com padx=corner_radius;
            # sem isso sobra uma borda ao redor do painel.
            self.frame_stems.configure(corner_radius=0)
        except Exception:
            pass
        try:
            # O frame-base do painel (o próprio CTkScrollableFrame é um
            # tkinter.Frame) recebe a cor-chave e vira "vidrado": seus pixels
            # ficam transparentes e a capa ÚNICA desenhada no viewport
            # (_parent_canvas) aparece atrás de tudo. A cor-chave é a cor de
            # fundo do TEMA (cor_vidro()): assim o anti-aliasing dos textos
            # casa com pixels normais (sem franja). O frame PAI (_parent_frame)
            # mantém a cor do tema — pintá-lo de cor-chave vazaria pela coluna
            # da scrollbar.
            tk.Frame.configure(self.frame_stems, bg=cor_vidro())
            tornar_vidrado(self.frame_stems)
        except Exception:
            pass
        # O viewport volta ao fundo do TEMA (não magenta): arquivos sem capa
        # não podem mostrar o painel colorido. Re-aplicado a cada tema/capa.
        try:
            self._cv_painel.configure(bg=cor_bg_atual())
        except Exception:
            pass
        # Cliques/scroll sobre pixels "vidrados" atravessam até o canvas de
        # viewport: mapeamos para seek/scroll manualmente.
        self._cv_painel.bind("<Button-1>", self._ao_clique_painel)
        self._cv_painel.bind("<B1-Motion>", self._ao_clique_painel)
        self._cv_painel.bind("<MouseWheel>", self._ao_scroll_painel)
        # add="+" é OBRIGATÓRIO aqui: o CTkScrollableFrame usa <Configure> no
        # canvas (_fit_frame_dimensions_to_canvas) para esticar o frame interno
        # à largura total. bind() sem add="+" SUBSTITUI esse handler e as linhas
        # de stems ficariam espremidas à esquerda (largura 1).
        self._cv_painel.bind("<Configure>", self._ao_redimensionar_painel, add="+")

        # --- Barra inferior: player completo ---
        player_bar = ctk.CTkFrame(self)
        player_bar.grid(row=3, column=0, sticky="ew", padx=16, pady=(0, 16))
        player_bar.grid_columnconfigure(4, weight=1)

        self.btn_play = ctk.CTkButton(player_bar, text="▶", width=56, height=40,
                                       font=ctk.CTkFont(size=18), command=self._play_pause)
        self.btn_play.grid(row=0, column=0, padx=(12, 4), pady=10)
        ctk.CTkButton(player_bar, text="⏹", width=44, height=40,
                      font=ctk.CTkFont(size=16), fg_color="#8a2f2f", hover_color="#6e2525",
                      command=self._parar).grid(row=0, column=1, padx=4, pady=10)

        tempo = ctk.CTkFrame(player_bar, fg_color="transparent")
        tempo.grid(row=0, column=2, padx=8, pady=10)
        ctk.CTkLabel(tempo, textvariable=self.tempo_lbl, font=ctk.CTkFont(family="Consolas", size=13)).grid(row=0, column=0)
        ctk.CTkLabel(tempo, textvariable=self.faixa_lbl, text_color="gray",
                     font=ctk.CTkFont(size=11)).grid(row=1, column=0)

        self.wave = WaveformArea(player_bar, on_seek=self._seek, height=72)
        self.wave.grid(row=0, column=4, sticky="nsew", padx=8, pady=10)
        self._todos_waves.append(self.wave)
        player_bar.grid_rowconfigure(0, weight=1)

        vol = ctk.CTkFrame(player_bar, fg_color="transparent", width=205)
        vol.grid(row=0, column=5, padx=(4, 14), pady=10)
        vol.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(vol, text="Volume", text_color="gray", font=ctk.CTkFont(size=11)).grid(row=0, column=0, sticky="w")
        vol_linha = ctk.CTkFrame(vol, fg_color="transparent")
        vol_linha.grid(row=1, column=0, sticky="ew")
        vol_linha.grid_columnconfigure(0, weight=1)
        self.vol_slider = ctk.CTkSlider(vol_linha, from_=0, to=1, command=self._set_volume)
        self.vol_slider.set(0.8)
        self.vol_slider.grid(row=0, column=0, sticky="ew", padx=(0, 6))
        self.vol_pct_lbl = ctk.CTkLabel(vol_linha, text="80%", width=38, anchor="e",
                                         font=ctk.CTkFont(family="Consolas", size=11, weight="bold"))
        self.vol_pct_lbl.grid(row=0, column=1, sticky="e")

        # (Velocidade e Pitch moram na janela do Equalizador — pedido da
        #  sessão 25: barra inferior fica só com o volume master.)
        if self.player is None:
            self._log("AVISO: nenhum dispositivo de áudio disponível; reprodução desativada.")

    # ---------------- ações: arquivos ----------------
    def _escolher_arquivo(self):
        from tkinter import filedialog
        path = filedialog.askopenfilename(title="Escolha o arquivo de áudio", filetypes=FORMATOS_SUPORTADOS)
        if path:
            self._carregar_arquivo_externo(path)

    def _carregar_arquivo_externo(self, path: str):
        """Fluxo ÚNICO de carregamento (dialog "Abrir música" OU drag&drop):
        prepara tudo, mas NÃO processa nada — o usuário precisa clicar em
        "Enviar" (pedido da sessão 31)."""
        self.arquivo_entrada.set(path)
        self._carregar_capa(path)  # capa embutida do MP3 vira marca d'água (se houver)
        self._eq_reset_ui()         # música nova => equalizador volta a 0 dB
        # música nova => velocidade volta a 1,0x e pitch a 0
        self._vel_sync_ui(0)
        self._pitch_sync_ui(0)
        if self.player:
            try:
                self.player.set_velocidade(1.0)
                self.player.set_pitch(0)
            except Exception:
                pass
        self._pasta_custom = False
        self.pasta_saida.set(pasta_saida_padrao(path, MODELOS[self.modelo_lbl.get()]))
        self.bpm_var.set("BPM: analisando…")
        self._bpm_base = 0
        self._atualizar_lbls_bpm()
        threading.Thread(target=self._calcular_bpm, args=(path,), daemon=True).start()
        # Habilita o botão Enviar (se não houver separação em andamento —
        # nesse caso o botão continua como "Cancelar").
        if not (self._sep_proc is not None and self._sep_proc.poll() is None):
            self._set_btn_enviar_enviar()
        self.status_var.set(f"🎵 {os.path.basename(path)} — clique em "
                            f"\"Enviar\" para separar os stems.")

    def _calcular_bpm(self, caminho: str):
        """Roda em thread de fundo: estima o BPM do arquivo de entrada."""
        try:
            bpm = audio_utils.estimar_bpm(caminho)
        except Exception:
            bpm = 0
        if bpm:
            self.after(0, lambda: self._definir_bpm(bpm))
        else:
            self.after(0, lambda: self._definir_bpm(0))

    def _definir_bpm(self, bpm: int):
        """BPM detectado da música atual: atualiza menu + labels de velocidade
        e SINCRONIZA o metrônomo (ele sempre segue a música — sessão 31)."""
        self._bpm_base = int(bpm or 0)
        self.bpm_var.set(f"BPM: ≈ {self._bpm_base}" if self._bpm_base else "BPM: —")
        self._atualizar_lbls_bpm()
        self._met_bpm = self._bpm_base
        if self._met_win is not None:
            try:
                if self._met_win.winfo_exists():
                    if self._met_info_lbl is not None:
                        self._met_info_lbl.configure(text=self._met_txt_sync())
                    if self._met_ativo:
                        self._met_reanc = True  # novo BPM => re-ancora a grade
            except Exception:
                pass

    def _met_txt_sync(self) -> str:
        """Texto do aviso de sincronia na janela do metrônomo."""
        if self._bpm_base:
            return (f"🔗 Sincronizado com a música: BPM ≈ {self._bpm_base} "
                    f"(segue também a velocidade do Equalizador)")
        return "🔗 Abra uma música para sincronizar — o metrônomo segue o BPM dela"

    def _txt_bpm_atual(self) -> str:
        """Texto do display de BPM efetivo (BPM detectado × velocidade atual)."""
        if self._bpm_base:
            return f"BPM ≈ {max(1, round(self._bpm_base * self._vel_pendente))}"
        return "BPM: —"

    def _atualizar_lbls_bpm(self):
        """Atualiza os displays de BPM efetivo (barra inferior + janela do EQ)."""
        txt = self._txt_bpm_atual()
        if self._eq_bpm_lbl is not None:
            try:
                self._eq_bpm_lbl.configure(text=txt)
            except Exception:
                pass

    def _escolher_pasta(self):
        from tkinter import filedialog
        path = filedialog.askdirectory(title="Escolha a pasta de saída")
        if path:
            self._pasta_custom = True
            self.pasta_saida.set(path)

    def _modelo_mudou(self, _valor=None):
        """Ao trocar o modelo de IA, atualiza a pasta de saída padrão para a
        subpasta daquele modelo (só se o usuário não escolheu pasta manualmente)."""
        entrada = self.arquivo_entrada.get().strip()
        if entrada and not self._pasta_custom:
            self.pasta_saida.set(pasta_saida_padrao(entrada, MODELOS[self.modelo_lbl.get()]))

    def _abrir_pasta_entrada(self):
        p = self.arquivo_entrada.get().strip()
        if p and os.path.exists(os.path.dirname(p)):
            os.startfile(os.path.dirname(p))

    def _abrir_pasta_saida(self):
        p = self.pasta_saida.get().strip()
        if p and os.path.isdir(p):
            os.startfile(p)

    def _set_volume(self, v):
        try:
            self.vol_pct_lbl.configure(text=f"{int(round(float(v) * 100))}%")
        except Exception:
            pass
        if self.player:
            self.player.set_volume(float(v))

    def _set_volume_stem(self, i: int, v: float):
        """Volume individual de um stem (slider da linha), AO VIVO — ajusta só
        o set_volume do canal, sem reiniciar nada (zero pausas/clicks)."""
        if self.player:
            self.player.set_volume_stem(i, v)

    # ---------------- configurações e ajuda ----------------
    def _abrir_configuracoes(self):
        win = ctk.CTkToplevel(self)
        self._aplicar_icone_em(win)
        win.title("Configurações")
        win.geometry("440x380")
        win.resizable(False, False)
        win.transient(self)
        win.grid_columnconfigure(0, weight=1)

        def rotulo(txt):
            ctk.CTkLabel(win, text=txt, font=ctk.CTkFont(weight="bold")).grid(
                row=rotulo.n, column=0, sticky="w", padx=18, pady=(14, 2))
            rotulo.n += 1
        rotulo.n = 0

        # --- Pasta de saída ---
        rotulo("Pasta de saída (stems separados)")
        linha_p = ctk.CTkFrame(win, fg_color="transparent")
        linha_p.grid(row=rotulo.n, column=0, sticky="ew", padx=18)
        linha_p.grid_columnconfigure(0, weight=1)
        rotulo.n += 1
        ctk.CTkEntry(linha_p, textvariable=self.pasta_saida).grid(
            row=0, column=0, sticky="ew", padx=(0, 6))
        ctk.CTkButton(linha_p, text="Procurar…", width=90,
                      command=self._escolher_pasta).grid(row=0, column=1)
        ctk.CTkButton(linha_p, text="Usar padrão", width=90, fg_color="transparent",
                      border_width=1, text_color=("#1a1a1a", "#DCE4EE"),
                      command=self._usar_pasta_padrao).grid(
            row=0, column=2, padx=(6, 0))

        # --- Tema ---
        rotulo("Tema")
        tema_var = ctk.StringVar(value="Escuro" if self._tema_atual == "dark" else "Claro")
        ctk.CTkOptionMenu(win, variable=tema_var, values=["Escuro", "Claro"],
                          command=self._trocar_tema).grid(
            row=rotulo.n, column=0, sticky="ew", padx=18, pady=(2, 0))
        rotulo.n += 1

        # --- Modelo de IA ---
        rotulo("Modelo de IA")
        ctk.CTkOptionMenu(win, variable=self.modelo_lbl, values=list(MODELOS.keys()),
                          command=self._modelo_mudou).grid(
            row=rotulo.n, column=0, sticky="ew", padx=18, pady=(2, 0))
        rotulo.n += 1

        # --- Dispositivo ---
        rotulo("Dispositivo")
        ctk.CTkOptionMenu(win, variable=self.dispositivo_lbl, values=DISPOSITIVOS).grid(
            row=rotulo.n, column=0, sticky="ew", padx=18, pady=(2, 0))
        rotulo.n += 1

        ctk.CTkButton(win, text="Fechar", command=win.destroy).grid(
            row=rotulo.n, column=0, pady=18, padx=18, sticky="e")

    def _usar_pasta_padrao(self):
        """Volta a pasta de saída para o padrão (subpasta do app por modelo)."""
        self._pasta_custom = False
        entrada = self.arquivo_entrada.get().strip()
        if entrada:
            self.pasta_saida.set(pasta_saida_padrao(entrada, MODELOS[self.modelo_lbl.get()]))

    def _trocar_tema(self, nome: str):
        """Alterna claro/escuro: CTk + paleta dos canvases de waveform."""
        modo = "light" if nome.strip().lower().startswith("clar") else "dark"
        self._tema_atual = modo
        ctk.set_appearance_mode(modo)
        if modo == "light":
            # Sessão 31: paleta clara mais harmoniosa (frio/quase branco +
            # azul de destaque), alinhada ao fundo CTk (#f6f8fa) — sem emendas.
            define_paleta(bg="#f6f8fa", barra="#8b949e", tocado="#0969da",
                          linha="#d97706", glow="#f0dfc0", mudo="#cdd4dc",
                          placeholder="#6e7781", outline="#848d97")
        else:
            define_paleta(bg="#181a20", barra="#3d4351", tocado="#3B8ED0",
                          linha="#f5a623", glow="#7a5210", mudo="#3a3f4b",
                          placeholder="#5a5f6c", outline="#8b96ab")
        # define_paleta() atualizou a cor-chave (cor de fundo do tema). A troca
        # de tema também repinta as camadas do painel rolável (o CTk reseta o
        # bg do frame-base); re-aplica bg (= nova cor-chave) e a key no
        # frame-base e em cada linha, para o painel continuar transparente
        # revelando a capa atrás de tudo.
        try:
            tk.Frame.configure(self.frame_stems, bg=cor_vidro())
            tornar_vidrado(self.frame_stems)
        except Exception:
            pass
        # As linhas de stem usam o fundo OPACO do tema (não são vidradas);
        # na troca de tema a cor delas também precisa acompanhar.
        for linha in self._linhas_stems:
            try:
                linha.configure(bg=cor_vidro())
            except Exception:
                pass
        # FIX modo claro (sessão 25): widgets CTk criados com
        # fg_color="transparent" capturam a cor de fundo do mestre UMA única
        # vez, NA CRIAÇÃO; na troca de tema essa cor fica obsoleta => caixas
        # escuras no modo claro. Percorremos a árvore e repintamos esses
        # widgets com a cor-chave do novo tema (marcador permanente no
        # widget, para funcionar também nas trocas seguintes).
        cor = cor_vidro()

        def _fix_transparentes(w):
            try:
                marcado = getattr(w, "_fix_fg_transparent", False)
                transparente = w.cget("fg_color") == "transparent"
            except Exception:
                marcado = False
                transparente = False
            if marcado or transparente:
                try:
                    w._fix_fg_transparent = True
                    w.configure(fg_color=cor)
                except Exception:
                    pass
            try:
                filhos = w.winfo_children()
            except Exception:
                filhos = []
            for f in filhos:
                _fix_transparentes(f)

        for f in self.winfo_children():
            _fix_transparentes(f)
        for w in self._todos_waves:
            try:
                w.redesenhar_se_tem_dados()
            except Exception:
                pass
        # Sliders verticais do EQ acompanham o novo tema (se a janela estiver aberta)
        if self._eq_win is not None:
            try:
                if self._eq_win.winfo_exists():
                    self._estilizar_sliders_eq()
            except Exception:
                pass
        # A capa do painel é re-mesclada com a nova cor do tema.
        self._redesenhar_capa_painel()

    def _abrir_ajuda(self):
        win = ctk.CTkToplevel(self)
        self._aplicar_icone_em(win)
        win.title("Ajuda")
        win.geometry("640x520")
        win.transient(self)
        win.grid_columnconfigure(0, weight=1)
        win.grid_rowconfigure(0, weight=1)
        texto = (
            "COMO USAR\n"
            "─────────\n"
            "1. Abra um arquivo de áudio (MP3, WAV, FLAC ou OGG) com \"📂\n"
            "   Abrir música\" OU arraste-o para dentro da janela (drag & drop).\n"
            "   Nada é processado automaticamente: clique em \"🚀 Enviar\" para\n"
            "   começar a separação. Durante o processo o botão vira \"✖\n"
            "   Cancelar\" — clique nele se quiser desistir no meio do caminho.\n\n"
            "2. Quando terminar, cada instrumento aparece como uma linha com:\n"
            "   • Checkbox — liga/desliga AO VIVO (sem pausar a música)\n"
            "   • Waveform — clique em qualquer onda para ir àquele ponto\n"
            "   • Slider — volume individual daquele instrumento\n\n"
            "3. Use ▶/⏸ na barra inferior para tocar/pausar o mix, e o slider\n"
            "   \"Volume\" da barra inferior para o volume GERAL (ele escala\n"
            "   todos os canais proporcionalmente).\n\n"
            "4. \"✅ Selecionar todos\" / \"⬜ Desmarcar todos\" fazem o mesmo\n"
            "   que marcar/desmarcar os checkboxes, de uma vez.\n\n"
            "5. \"🥁 Metrônomo\" (menu superior): as batidas tocam SEMPRE\n"
            "   sincronizadas com a música em reprodução (BPM da música ×\n"
            "   velocidade do Equalizador — não há controle manual de BPM).\n"
            "   O combobox \"Compasso\" (2/4, 3/4, 4/4, 5/4, 6/8, 7/8) define\n"
            "   em quais tempos o acento (clique agudo) cai.\n\n"
            "6. Janela do Equalizador: 5 bandas de frequência com sliders\n"
            "   VERTICAIS (±12 dB, cada um de cima para baixo) + slider\n"
            "   \"Velocidade\" (0,5x–2x, time-stretch que NÃO altera o tom)\n"
            "   com BPM efetivo ao lado + slider \"Pitch\" (±12 semitons,\n"
            "   altera o tom SEM mudar a velocidade). O botão \"Reset\" volta\n"
            "   TUDO ao padrão: 0 dB nas bandas, 1,0x de velocidade e 0 st.\n\n"
            "CONFIGURAÇÕES\n"
            "─────────\n"
            "• Pasta de saída: padrão é <pasta do app>\\stems\\<música>\\<modelo>.\n"
            "• Tema: claro ou escuro.\n"
            "• Modelo de IA: \"HTDemucs\" (4 stems) é o mais rápido; \"HTDemucs 6S\"\n"
            "  separa também guitarra e piano (6 stems), mais lento.\n"
            "• Dispositivo: \"GPU NVIDIA (CUDA)\" acelera se houver placa;\n"
            "  sem GPU ou com GPU AMD, use CPU (mais lento, funciona igual).\n\n"
            "A separação usa a IA Demucs (facebookresearch/demucs) e roda\n"
            "100% no seu computador — nada é enviado para a internet."
        )
        ctk.CTkLabel(win, text=texto, justify="left", font=ctk.CTkFont(family="Consolas", size=12),
                     anchor="nw").grid(row=0, column=0, sticky="nsew", padx=18, pady=14)
        ctk.CTkButton(win, text="Fechar", command=win.destroy).grid(
            row=1, column=0, pady=(0, 14), padx=18, sticky="e")

    def _log(self, msg: str):
        """Substitui o antigo campo de log: extrai % de progresso do Demucs
        e mostra erros no status. Chamado de threads de fundo."""
        m = _RE_PROG.search(msg)
        if m:
            pct = int(m.group(1))
            self.after(0, self._set_progresso, pct / 100.0)
        if "erro" in msg.lower() or "error" in msg.lower() or "traceback" in msg.lower():
            self.after(0, lambda: self.status_var.set(f"❌ {msg[:180]}"))

    def _nome_arquivo_barra(self) -> str:
        """Nome do arquivo aberto, para exibir no lugar de '100%' quando a
        barra completa. Truncado no meio se for muito longo."""
        p = self.arquivo_entrada.get().strip()
        if not p:
            return "100%"
        nome = os.path.basename(p)
        if len(nome) > 80:
            nome = nome[:38] + "…" + nome[-38:]
        return nome

    def _centralizar_pct(self, event=None):
        """Mantém o texto do % centrado na barra quando ela redimensiona."""
        if self._pct_id is None:
            return
        try:
            c = self.progresso._canvas
            w = max(c.winfo_width(), 1)
            h = max(c.winfo_height(), 1)
            c.coords(self._pct_id, w // 2, h // 2)
        except Exception:
            pass

    def _set_progresso(self, frac: float):
        frac = max(0.0, min(1.0, frac))
        self.progresso.set(frac)
        if frac >= 1.0:
            txt = self._nome_arquivo_barra()
        else:
            txt = f"{frac * 100:.0f}%"
        if self._pct_id is not None:
            try:
                self.progresso._canvas.itemconfigure(self._pct_id, text=txt)
                self._centralizar_pct()
            except Exception:
                pass
        elif self.lbl_pct is not None:
            self.lbl_pct.configure(text=txt)

    def _aplicar_icone_em(self, janela):
        """Aplica o ícone do app (icone.ico) à barra de título de qualquer
        janela (principal ou Toplevel: Equalizador, Configurações, Ajuda)."""
        icone = os.path.join(dir_base(), "icone.ico")
        if not os.path.exists(icone):
            try:
                _atalho_mod.gerar_icone(icone)
            except Exception:
                return
        try:
            janela.iconbitmap(icone)  # barra de título (Windows)
        except Exception:
            try:
                from PIL import Image, ImageTk
                img = ImageTk.PhotoImage(file=icone)
                janela.iconphoto(True, img)
            except Exception:
                pass

    def _aplicar_icone_janela(self):
        """Aplica o ícone gerado (icone.ico) à janela principal."""
        self._aplicar_icone_em(self)

    def _info_hardware(self):
        ok, nome = detectar_gpu_torch()
        if ok:
            txt = f"🖥️ GPU NVIDIA: {nome}"
            self._log(f"GPU detectada: {nome} — separação acelerada (CUDA).")
        else:
            txt = "🖥️ CPU (sem GPU CUDA — PCs sem GPU e GPUs AMD usam CPU)"
            self._log("Sem GPU CUDA disponível: a separação rodará em CPU (mais lenta).")
        self.after(0, lambda: self.lbl_hw.configure(text=txt))

    # ---------------- drag & drop (Win32 puro) ----------------
    def _habilitar_dropfiles(self, raiz):
        """Ativa drag&drop em toda a árvore de widgets (subclass por HWND)."""
        if not _EH_WIN:
            return
        self._subtree_dnd(raiz)

    def _subtree_dnd(self, w):
        try:
            hwnd = int(w.winfo_id())
        except Exception:
            hwnd = 0
        if hwnd:
            self._subclassar_hwnd(hwnd)
        try:
            filhos = w.winfo_children()
        except Exception:
            return
        for f in filhos:
            self._subtree_dnd(f)

    def _subclassar_hwnd(self, hwnd: int):
        if hwnd in self._old_wndprocs:
            return
        try:
            _shell32.DragAcceptFiles(ctypes.c_void_p(hwnd), True)
            old = _user32.SetWindowLongPtrW(ctypes.c_void_p(hwnd), _GWLP_WNDPROC,
                                            ctypes.cast(self._dnd_cb, ctypes.c_void_p))
            if old:
                self._old_wndprocs[hwnd] = old
        except Exception:
            pass

    def _dnd_proc(self, hwnd, msg, wParam, lParam):
        """WndProc compartilhado: captura WM_DROPFILES, repassa o resto ao Tk.

        Sessão 32 (bug fix): NUNCA chamar Tkinter (after/tk.call) daqui. Um
        callback ctypes invocado pelo message loop do Windows que chame Tcl
        corrompe o estado do interpretador (PyEval_RestoreThread, GIL
        released) e derruba o app. Então apenas enfileiramos o HDROP (append
        em list é atômico sob o GIL); o poller _verificar_drops, na main
        thread, processa a fila de forma segura."""
        if msg == _WM_DROPFILES and wParam:
            try:
                self._drop_pendente.append(int(wParam))
            except Exception:
                pass
            return 0
        old = self._old_wndprocs.get(int(hwnd), 0)
        return _user32.CallWindowProcW(old, ctypes.c_void_p(hwnd), msg,
                                       wParam, lParam)

    def _verificar_drops(self):
        """Poller da main thread: drena a fila de HDROPs enfileirados pelo
        callback Win32 e carrega o primeiro arquivo de cada drop."""
        try:
            while self._drop_pendente:
                h = self._drop_pendente.pop(0)
                self._processar_drop(h)
        except Exception:
            pass
        self.after(120, self._verificar_drops)

    def _processar_drop(self, hdrop: int):
        """HDROP => caminhos; carrega o primeiro arquivo solto."""
        if not _EH_WIN:
            return
        try:
            n = _shell32.DragQueryFileW(ctypes.c_void_p(hdrop), 0xFFFFFFFF, None, 0)
            for i in range(int(n)):
                buf = ctypes.create_unicode_buffer(512)
                _shell32.DragQueryFileW(ctypes.c_void_p(hdrop), i, buf, 512)
                caminho = buf.value.strip()
                if caminho and os.path.isfile(caminho):
                    self._carregar_arquivo_externo(caminho)
                    return
        except Exception:
            pass
        finally:
            try:
                _shell32.DragFinish(ctypes.c_void_p(hdrop))
            except Exception:
                pass

    # ---------------- separação ----------------
    def _set_btn_enviar_enviar(self):
        """Botão volta ao estado 'Enviar' (azul do tema)."""
        try:
            self.btn_enviar.configure(text="🚀  Enviar", state="normal",
                                      fg_color=("#3B8ED0", "#1F6AA5"),
                                      hover_color=("#36719F", "#144870"))
        except Exception:
            pass

    def _set_btn_enviar_cancelar(self):
        """Botão vira 'Cancelar' (vermelho) enquanto separa."""
        try:
            self.btn_enviar.configure(text="✖  Cancelar", state="normal",
                                      fg_color="#8a2f2f", hover_color="#6e2525")
        except Exception:
            pass

    def _enviar_ou_cancelar(self):
        """Botão Enviar/Cancelar: inicia a separação ou desiste dela."""
        if self._sep_proc is not None and self._sep_proc.poll() is None:
            self._cancelar_separacao()
        else:
            self._iniciar_separacao()

    def _iniciar_separacao(self):
        entrada = self.arquivo_entrada.get().strip()
        if not entrada or not os.path.isfile(entrada):
            self.status_var.set("⚠️  Escolha um arquivo de áudio válido primeiro "
                               "(botão \"Abrir música\" ou arraste um arquivo).")
            return
        if self._sep_proc is not None and self._sep_proc.poll() is None:
            self.status_var.set("⏳ Separação já em andamento…")
            return
        # Garante que a capa do MP3 seja carregada mesmo se a separação for
        # iniciada por outro caminho (ex.: campo de texto editado à mão).
        self._carregar_capa(entrada)

        modelo = MODELOS[self.modelo_lbl.get()]
        if self._pasta_custom:
            saida = self.pasta_saida.get().strip() or pasta_saida_padrao(entrada, modelo)
        else:
            # sempre coerente com o modelo escolhido (subpasta por modelo)
            saida = pasta_saida_padrao(entrada, modelo)
        os.makedirs(saida, exist_ok=True)
        self.pasta_saida.set(saida)
        disp = self.dispositivo_lbl.get()
        if disp == "GPU NVIDIA (CUDA)":
            ok, nome = detectar_gpu_torch()
            if not ok:
                self._log("AVISO: 'GPU NVIDIA' pedido mas não há CUDA — usando CPU.")
                disp = "Somente CPU"

        self._set_progresso(0.0)
        self.status_var.set("Separando… (clique em \"Cancelar\" para desistir)")
        self._limpar_stems()
        self._sep_cancelado = False
        self._set_btn_enviar_cancelar()

        # A separação roda em PROCESSO FILHO (--separar-bg): só assim o botão
        # "Cancelar" interrompe de verdade a conversão no meio (um thread
        # Python não pode ser abortado no meio de um cálculo do torch). O
        # filho imprime o progresso no stdout; o pai lê e alimenta a barra.
        if getattr(sys, "frozen", False):
            cmd = [sys.executable, "--separar-bg", entrada, saida, modelo, disp]
        else:
            cmd = [sys.executable, os.path.abspath(__file__),
                   "--separar-bg", entrada, saida, modelo, disp]
        env = dict(os.environ, PYTHONIOENCODING="utf-8")
        flags = 0
        if _EH_WIN:
            flags |= getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        try:
            self._sep_proc = subprocess.Popen(
                cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                env=env, creationflags=flags)
        except Exception as e:
            self._sep_proc = None
            self._set_btn_enviar_enviar()
            self._separacao_erro(str(e))
            return
        threading.Thread(target=self._ler_progresso_filho, daemon=True).start()
        threading.Thread(target=self._aguardar_separacao, args=(self._sep_gen,),
                         daemon=True).start()

    def _cancelar_separacao(self):
        """Cancela a separação em andamento (mata o processo filho)."""
        proc = self._sep_proc
        if proc is None or proc.poll() is not None:
            return
        self._sep_cancelado = True
        self.status_var.set("🚫 Cancelando separação…")
        try:
            proc.terminate()
            try:
                proc.wait(timeout=15)
            except Exception:
                proc.kill()
        except Exception:
            pass

    def _ler_progresso_filho(self):
        """Lê o stdout do processo filho e alimenta a barra de progresso.
        Decode incremental UTF-8 (chunks podem cortar caracteres no meio)."""
        proc = self._sep_proc
        if proc is None or proc.stdout is None:
            return
        writer = _QueueWriter(self._log)
        dec = codecs.getincrementaldecoder("utf-8")(errors="replace")
        try:
            while True:
                chunk = proc.stdout.read1(4096)
                if not chunk:
                    break
                texto = dec.decode(chunk)
                if texto:
                    writer.write(texto)
        except Exception:
            pass
        finally:
            try:
                resto = dec.decode(b"", True)
                if resto:
                    writer.write(resto)
                writer.flush()
            except Exception:
                pass

    def _aguardar_separacao(self, gen: int):
        """Espera o processo filho terminar e mostra o resultado."""
        proc = self._sep_proc
        if proc is None:
            return
        try:
            codigo = proc.wait()
        except Exception:
            codigo = 1
        if gen != self._sep_gen:
            return  # waiter de uma separação mais antiga; ignora
        self._sep_proc = None
        self._set_btn_enviar_enviar()
        if self._sep_cancelado:
            self._set_progresso(0.0)
            self.status_var.set("🚫 Separação cancelada pelo usuário.")
            return
        if codigo == 0:
            saida = self.pasta_saida.get().strip()
            stems = []
            for raiz, _, arquivos in os.walk(saida):
                for f in arquivos:
                    if f.lower().endswith(".wav"):
                        stems.append((os.path.splitext(f)[0], os.path.join(raiz, f)))
            stems.sort(key=lambda x: x[0])
            self.after(0, self._separacao_ok, stems, saida)
        else:
            self._separacao_erro(f"o processo de separação terminou com código {codigo}")

    def _separacao_ok(self, stems, pasta):
        self._set_progresso(1.0)
        self._limpar_stems()
        if not stems:
            self.status_var.set("⚠️  Nenhum stem encontrado.")
            return
        for nome, caminho in stems:
            self._adicionar_stem(nome, caminho)
        self._atualizar_capas_stems()  # fatia a capa entre as linhas de stems
        if self.player and stems:
            self.player.set_stems([c for _, c in stems])
            self.faixa_lbl.set(f"🔊 {len(stems)} stems — prontos")
            self._montar_wave_principal([c for _, c in stems])
        self.status_var.set(f"✅ Concluído! {len(stems)} stem(s) em: {pasta}")
        self._log(f"Stems gerados: {', '.join(n for n, _ in stems)}")
        self._log("Dica: desmarque um stem para silenciá-lo ao vivo (a onda dele fica reta).")

    def _separacao_erro(self, msg):
        self.status_var.set(f"❌ Erro: {msg}")

    def _limpar_stems(self):
        for w in self.frame_stems.winfo_children():
            w.destroy()
        self.stems = []
        self._todos_waves = [self.wave]  # só o principal; os dos stems foram destruídos
        self._linhas_stems = []
        if self.player:
            self.player.set_stems([])

    def _adicionar_stem(self, nome: str, caminho: str):
        var = ctk.BooleanVar(value=True)  # padrão: todos selecionados (audíveis)
        cat = audio_utils.classificar_stem(nome)
        idx = len(self.stems)
        stem = {"nome": nome, "caminho": caminho, "var": var, "cat": cat, "wave": None, "led": None}
        self.stems.append(stem)

        # A capa do MP3 vira UMA imagem única de fundo de TODO o painel
        # (desenhada no canvas de viewport). A linha usa o fundo OPACO do
        # tema: NÃO aplicar "vidro" (janela layered) aqui — duas janelas
        # layered encadeadas (linha dentro do frame-base) faziam os widgets
        # filhos (checkbox do stem) deixarem de receber cliques (bug v1.1).
        # A capa continua visível atrás de tudo pelo frame-base vidrado +
        # canvases de waveform vidrados.
        linha = tk.Frame(self.frame_stems, bg=cor_vidro(), highlightthickness=0)
        self._linhas_stems.append(linha)
        linha.grid(sticky="ew", padx=4, pady=4)
        linha.grid_columnconfigure(3, weight=1)
        # Coluna do rótulo com largura FIXA: garante que todos os canvases de
        # waveform tenham exatamente a mesma largura => as linhas laranja de
        # posição ficam perfeitamente alinhadas entre os stems.
        linha.grid_columnconfigure(1, minsize=120)

        ctk.CTkCheckBox(linha, text="", variable=var, width=18,
                        command=lambda s=stem, i=idx: self._alternar_stem(s, i)).grid(
            row=0, column=0, padx=(8, 0), pady=8)
        ctk.CTkLabel(linha, text=f"🎵 {nome_stem_pt(nome)}", width=110, anchor="w",
                     font=ctk.CTkFont(size=12, weight="bold"), justify="left").grid(
            row=0, column=1, padx=6, pady=8, sticky="w")
        # LED de atividade: acende (vermelho) quando o stem realmente faz som
        led = ctk.CTkLabel(linha, text="●", width=18, text_color="#3a3f4b",
                           font=ctk.CTkFont(size=13))
        led.grid(row=0, column=2, padx=(0, 2), pady=8)
        stem["led"] = led
        wave = WaveformArea(linha, height=48, on_seek=self._seek, vidro=True)
        wave.grid(row=0, column=3, sticky="nsew", padx=4, pady=6)
        self._todos_waves.append(wave)
        stem["wave"] = wave
        # Volume individual deste stem (AO VIVO, sem pausas). Rótulo "Vol" bem
        # pequeno antes do slider indica que ele controla volume.
        vol_box = ctk.CTkFrame(linha, fg_color="transparent")
        vol_box.grid(row=0, column=4, padx=(6, 14), pady=8)
        ctk.CTkLabel(vol_box, text="Vol", text_color="gray",
                     font=ctk.CTkFont(size=9)).grid(row=0, column=0, padx=(0, 2))
        vol_stem = ctk.CTkSlider(vol_box, from_=0, to=1, width=90,
                                 command=lambda v, i=idx: self._set_volume_stem(i, float(v)))
        vol_stem.set(1.0)
        vol_stem.grid(row=0, column=1, padx=(0, 0))
        # Calcula os picos em segundo plano para não travar a UI
        threading.Thread(target=self._carregar_wave_bg, args=(caminho, wave), daemon=True).start()
        self._habilitar_dropfiles(linha)  # drop também sobre a linha do stem

    def _carregar_wave_bg(self, caminho: str, wave):
        """Calcula os picos do arquivo em thread e desenha na UI via after()."""
        try:
            from audio_utils import calcular_picos
            mins, maxs, dur = calcular_picos(caminho, 800)
            self.after(0, lambda: wave.carregar_dados(mins, maxs, dur))
        except Exception:
            pass

    def _alternar_stem(self, stem: dict, idx: int):
        """Marca/desmarca um stem: muda o ÁUDIO AO VIVO e a onda, sem pausar."""
        audivel = stem["var"].get()
        if stem.get("wave") is not None:
            stem["wave"].definir_mudo(not audivel)
        if self.player:
            self.player.alternar_stem(idx, audivel)
        n = sum(1 for s in self.stems if s["var"].get())
        self.faixa_lbl.set(f"🔊 {n}/{len(self.stems)} stems audíveis")

    def _selecionar_todos(self, marcar: bool):
        """Botões 'Selecionar todos' / 'Desmarcar todos'."""
        if not self.stems:
            return
        for s in self.stems:
            s["var"].set(marcar)
        for i, s in enumerate(self.stems):
            self._alternar_stem(s, i)

    # ---------------- player ----------------
    def _montar_wave_principal(self, caminhos: list):
        """Waveform inferior = SOMA de todos os stems (calculada em segundo plano)."""
        def bg():
            try:
                mins, maxs, dur = audio_utils.picos_do_mix(caminhos, 800)
                self.after(0, lambda: self.wave.carregar_dados(mins, maxs, dur))
            except Exception:
                pass
        threading.Thread(target=bg, daemon=True).start()

    def _play_pause(self):
        if not self.player:
            self.status_var.set("⚠️ Sem dispositivo de áudio.")
            return
        p = self.player
        if p.tocando:
            p.pausar()
            self.btn_play.configure(text="▶")
        elif p.pausado:
            p.retomar()
            self.btn_play.configure(text="⏸")
        elif p.ativo and p.algum_ativo:
            ini = 0.0 if p.duracao <= 0 or p.posicao() >= p.duracao - 0.05 else p.posicao()
            p.iniciar(ini)
            self.btn_play.configure(text="⏸")
            self.status_var.set("🔊 Tocando o mix ao vivo dos stems marcados.")
        else:
            self.status_var.set("⏹ Separe um arquivo primeiro (ou marque ao menos 1 stem).")

    def _parar(self):
        if self.player:
            self.player.parar()
        self.btn_play.configure(text="▶")
        self.tempo_lbl.set("00:00 / 00:00")
        self.wave.resetar_posicao()
        for s in self.stems:  # reseta a linha de posição em todos os waveforms
            if s.get("wave") is not None:
                s["wave"].resetar_posicao()
        self.faixa_lbl.set("—")

    def _seek(self, seg: float):
        if self.player and self.player.sons:
            self.player.seek(seg)
            self.btn_play.configure(text="⏸")
            # Move a linha de posição de TODOS os waveforms imediatamente
            # (mesmo pausado, sem esperar o próximo tick)
            dur = self.player.duracao
            if dur > 0:
                frac = max(0.0, min(1.0, seg / dur))
                for wv in self._todos_waves:
                    try:
                        wv.atualizar_frac(frac)
                    except Exception:
                        pass

    def _tick_player(self):
        """Atualiza tempo/waveform ~10x por segundo."""
        p = self.player
        # Resultado do equalizador (thread de fundo) pronto? Aplica no thread
        # principal aqui (troca amostras + relança canais se estiver tocando).
        if p is not None:
            res_eq = p.eq_resultado_pendente
            if res_eq is not None:
                try:
                    p.aplicar_resultado_eq(res_eq, getattr(self, "_eq_ganhos_ult", [0.0] * 5))
                    # Feedback real: o áudio JÁ está filtrado neste ponto.
                    n_atv = sum(1 for g in self._eq_ganhos_ult if abs(g) >= 1e-3)
                    self._eq_status(
                        f"🎚️ Equalizador aplicado: {n_atv} banda(s) ajustada(s)" if n_atv
                        else "🎚️ Equalizador em 0 dB (flat)")
                except Exception:
                    pass
        if p and p.ativo:
            pos = p.posicao()
            dur = p.duracao
            self.tempo_lbl.set(f"{fmt_tempo(pos)} / {fmt_tempo(dur) if dur > 0 else '--:--'}")
            frac = (pos / dur) if dur > 0 else 0.0  # mesma fração em tudo = linhas alinhadas
            for wv in self._todos_waves:
                try:
                    wv.atualizar_frac(frac)
                except Exception:
                    pass
            self._atualizar_leds(pos)
            if p.tocando and dur > 0 and pos >= dur - 0.05 and not p.som_ativo():
                p.congelar_fim()
                self.btn_play.configure(text="▶")
        self.after(50, self._tick_player)

    def _atualizar_leds(self, pos: float):
        """LED de atividade por stem: acende em vermelho quando o stem faz
        som de verdade (RMS acima do limiar de sensibilidade)."""
        p = self.player
        ligar = bool(p and p.tocando and p.ativo)
        for i, s in enumerate(self.stems):
            led = s.get("led")
            if led is None:
                continue
            ativo = False
            if ligar and not p.mudos[i]:
                try:
                    ativo = p.nivel_rms(i, pos) > LED_LIMIAR
                except Exception:
                    ativo = False
            try:
                # tuple (claro, escuro): apagado fica visível nos dois temas
                led.configure(text_color=("#ff453a", "#ff453a") if ativo
                              else ("#b8bfc9", "#3a3f4b"))
            except Exception:
                pass

    # ---------------- velocidade / pitch (janela do Equalizador) ----------------
    @staticmethod
    def _fmt_vel(ratio: float) -> str:
        return f"{ratio:.2f}".replace(".", ",") + "x"

    @staticmethod
    def _slider_vel_de_ratio(ratio: float) -> float:
        """Valor do slider (-2..+2, exponencial) que produz `ratio`."""
        return 2.0 * math.log2(max(1e-9, float(ratio)))

    def _vel_reset_1x(self):
        """Botão "1x": volta a velocidade para 1,0x."""
        self._vel_mudou(0)

    def _pitch_reset_0(self):
        """Botão "0": volta o pitch para 0 semitons."""
        self._pitch_mudou(0)

    def _vel_sync_ui(self, v_slider):
        """Estado único de velocidade: espelha no slider da janela do EQ
        (se aberta) e atualiza labels. CTkSlider.set() NÃO dispara command."""
        if self._eq_vel_slider is not None:
            try:
                self._eq_vel_slider.set(v_slider)
            except Exception:
                pass
        ratio = 2.0 ** (float(v_slider) / 2.0)
        self._vel_pendente = ratio
        txt = self._fmt_vel(ratio)
        if self._eq_vel_txt is not None:
            try:
                self._eq_vel_txt.configure(text=txt)
            except Exception:
                pass
        self._atualizar_lbls_bpm()

    def _pitch_sync_ui(self, semitons):
        """Estado único de pitch: espelha no slider da janela do EQ e no label."""
        if self._eq_pitch_slider is not None:
            try:
                self._eq_pitch_slider.set(semitons)
            except Exception:
                pass
        self._pitch_pendente = float(semitons)
        txt = f"{float(semitons):+.0f} st"
        if self._eq_pitch_txt is not None:
            try:
                self._eq_pitch_txt.configure(text=txt)
            except Exception:
                pass

    def _vel_mudou(self, v):
        """Slider de velocidade: -2 => 0,5x, 0 => 1,0x, +2 => 2,0x (exponencial).
        Aplica no player com debounce (WSOLA é caro)."""
        self._vel_sync_ui(v)
        if self._vel_aplicando_id is not None:
            try:
                self.after_cancel(self._vel_aplicando_id)
            except Exception:
                pass
        self._vel_aplicando_id = self.after(220, self._vel_aplicar)

    def _pitch_mudou(self, s):
        """Slider de pitch: -12..+12 semitons (resample + WSOLA compensa a
        duração => tom muda, velocidade NÃO). Debounce igual ao de velocidade."""
        self._pitch_sync_ui(s)
        if self._pitch_aplicando_id is not None:
            try:
                self.after_cancel(self._pitch_aplicando_id)
            except Exception:
                pass
        self._pitch_aplicando_id = self.after(220, self._pitch_aplicar)

    def _vel_aplicar(self):
        self._vel_aplicando_id = None
        if self.player:
            try:
                self.player.set_velocidade(self._vel_pendente)
            except Exception:
                pass

    def _pitch_aplicar(self):
        self._pitch_aplicando_id = None
        if self.player:
            try:
                self.player.set_pitch(self._pitch_pendente)
            except Exception:
                pass

    # ---------------- capa do MP3 como marca d'água ----------------
    def _carregar_capa(self, caminho: str):
        """Extrai a capa embutida do MP3 (se houver)."""
        self._capa_img = None
        try:
            if caminho.lower().endswith(".mp3"):
                self._capa_img = audio_utils.extrair_capa_mp3(caminho)
        except Exception:
            self._capa_img = None
        # A capa vira UMA imagem única de fundo de TODO o painel (atrás de
        # tudo); o waveform principal inferior NÃO exibe a capa.
        self._redesenhar_capa_painel()

    def _atualizar_capas_stems(self):
        """(Re)desenha a capa ÚNICA como fundo de todo o painel de stems."""
        self._redesenhar_capa_painel()

    def _redesenhar_capa_painel(self):
        """Desenha a capa do MP3 (esticada, mesclada ao tema) como item de
        FUNDO do canvas de viewport do painel — UMA imagem atrás de tudo."""
        cv = getattr(self, "_cv_painel", None)
        if cv is None:
            return
        try:
            cv.delete("capa_painel")
        except Exception:
            pass
        # O viewport usa o fundo do TEMA (não a cor-chave magenta): garante
        # também após trocas de tema, que repintam as camadas via CTk.
        try:
            cv.configure(bg=cor_bg_atual())
        except Exception:
            pass
        if self._capa_img is None:
            return
        w = max(int(cv.winfo_width()), 1)
        h = max(int(cv.winfo_height()), 1)
        if w <= 4 or h <= 4:
            return
        try:
            from PIL import Image
            # NÃO esticar na horizontal (pedido do usuário): preenche a altura
            # do painel preservando a proporção e centraliza horizontalmente.
            # As laterais ficam com a cor de fundo do tema.
            new_w = max(1, round(self._capa_img.width * h / self._capa_img.height))
            if new_w > w:
                new_w = w  # capa mais larga que o painel: limita (raro)
            img = self._capa_img.resize((new_w, h), Image.LANCZOS)
            bg_img = Image.new("RGB", img.size, cor_bg_atual())
            img = Image.blend(bg_img, img, 0.22)  # mesmo "véu" de antes
            fondo = Image.new("RGB", (w, h), cor_bg_atual())
            fondo.paste(img, ((w - new_w) // 2, 0))
            img = fondo
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            photo = tk.PhotoImage(data=buf.getvalue())
            cv.create_image(0, 0, anchor="nw", image=photo, tags="capa_painel")
            self._capa_photo_painel = photo  # referência (Tk não reter foto solta)
        except Exception:
            pass

    def _ao_redimensionar_painel(self, _=None):
        if getattr(self, "_capa_redim_id", None) is not None:
            try:
                self.after_cancel(self._capa_redim_id)
            except Exception:
                pass
        self._capa_redim_id = self.after(150, self._redesenhar_capa_painel)

    def _ao_scroll_painel(self, event):
        # Pixels "vidrados" são click-through: o scroll da roda sobre as
        # linhas chega aqui — repassa ao scroll do painel.
        try:
            self.frame_stems._parent_canvas.yview("scroll", int(-event.delta / 120), "units")
        except Exception:
            pass

    def _ao_clique_painel(self, event):
        # Clique/arraste sobre área vidrada ou vazia do painel => seek na
        # linha correspondente (mesma função do clique no waveform).
        # Sessão 32 (bug fix): exigir que o clique estejá DENTRO dos limites
        # do waveform (X e Y). Antes só o Y era checado, então clicar no
        # "vidro" da linha (checkbox à esquerda, volume à direita) fazia
        # seek para 0/fim (frac clampado) — parecia que o campo se estendia.
        p = self.player
        if not (p and p.ativo and p.duracao > 0):
            return
        for s in self.stems:
            wv = s.get("wave")
            if wv is None:
                continue
            x0 = wv.winfo_rootx()
            y0 = wv.winfo_rooty()
            w = max(1, wv.winfo_width())
            h = max(1, wv.winfo_height())
            if x0 <= event.x_root <= x0 + w and y0 <= event.y_root <= y0 + h:
                frac = max(0.0, min(1.0, (event.x_root - x0) / w))
                self._seek(frac * p.duracao)
                return

    # ---------------- equalizador (5 bandas) ----------------
    def _abrir_equalizador(self):
        """Janela com um slider de ganho por banda de frequência (±12 dB)."""
        if self._eq_win is not None:
            try:
                if self._eq_win.winfo_exists():
                    self._eq_win.lift()
                    return
            except Exception:
                pass
        win = ctk.CTkToplevel(self)
        self._eq_win = win
        self._aplicar_icone_em(win)
        win.title("🎚️  Equalizador")
        win.resizable(False, False)
        win.transient(self)
        win.grid_columnconfigure(1, weight=1)
        # Feedback do EQ mora AQUI dentro (sessão 25), não na página principal.
        # BUG corrigido (sessão 26): .grid() retorna None — o label PRECISA ser
        # atribuído antes do .grid(), senão _eq_status_lbl fica None para sempre
        # e a mensagem "Aplicando…" nunca aparece.
        self._eq_status_lbl = ctk.CTkLabel(win, text=" ", text_color="gray",
                                            font=ctk.CTkFont(size=10), anchor="w")
        self._eq_status_lbl.grid(row=0, column=0, columnspan=5,
                                 padx=14, pady=(8, 0), sticky="w")
        ctk.CTkLabel(win, text="Equalizador — 5 bandas (±12 dB)",
                     font=ctk.CTkFont(size=14, weight="bold")
                     ).grid(row=1, column=0, columnspan=5, padx=14, pady=(2, 6), sticky="w")
        # Sessão 31/32: sliders das bandas são VERTICAIS (SliderVertical
        # orient=vertical), com as 5 bandas lado a lado — visual de
        # equalizador gráfico (cada slider vai de cima para baixo).
        self._eq_sliders = []
        self._eq_lbls = []
        bandas = ctk.CTkFrame(win, fg_color="transparent")
        bandas.grid(row=2, column=0, columnspan=5, padx=14, pady=(6, 2))
        for i, (nome_banda, _freq) in enumerate(BANDAS_EQ_UI):
            col = ctk.CTkFrame(bandas, fg_color="transparent")
            col.grid(row=0, column=i, padx=10, pady=2)
            lbl = ctk.CTkLabel(col, text=self._fmt_db(0), width=56, anchor="center",
                               text_color="gray", font=ctk.CTkFont(size=10))
            lbl.grid(row=0, column=0)
            # Sessão 32: SliderVertical customizado (canvas) — o tk.Scale do
            # Windows usa tema nativo e ignora troughcolor/fg (sumia no fundo).
            sl = SliderVertical(col, from_=-12, to=12, resolution=1,
                                length=170, width=34, command=self._eq_mudou)
            sl.set(0)
            sl.grid(row=1, column=0, pady=(4, 2))
            ctk.CTkLabel(col, text=nome_banda, font=ctk.CTkFont(size=10)
                         ).grid(row=2, column=0)
            self._eq_sliders.append(sl)
            self._eq_lbls.append(lbl)
        self._estilizar_sliders_eq()
        # --- Velocidade (time-stretch WSOLA: muda duração, NÃO muda tom) ---
        r_vel = 3  # as 5 bandas verticais ocupam a row 2
        sep = ctk.CTkFrame(win, height=1, fg_color=("gray70", "gray30"))
        sep.grid(row=r_vel, column=0, columnspan=5, sticky="ew", padx=14, pady=(8, 2))
        # Sessão 26: velocidade e pitch usam a MESMA estrutura de colunas
        # (ambos com 5 colunas) => sliders idênticos em tamanho e alinhados.
        vel_row = ctk.CTkFrame(win, fg_color="transparent")
        vel_row.grid(row=r_vel + 1, column=0, columnspan=5,
                     padx=14, pady=(2, 2), sticky="ew")
        vel_row.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(vel_row, text="Velocidade", width=64, anchor="e",
                     font=ctk.CTkFont(size=11)).grid(row=0, column=0, padx=(0, 6))
        self._eq_vel_slider = ctk.CTkSlider(vel_row, from_=-2, to=2,
                                            command=self._vel_mudou)
        # Espelha o estado atual (set() não dispara command)
        self._eq_vel_slider.set(self._slider_vel_de_ratio(self._vel_pendente))
        self._eq_vel_slider.grid(row=0, column=1, sticky="ew", padx=(0, 6))
        self._eq_vel_txt = ctk.CTkLabel(vel_row, text=self._fmt_vel(self._vel_pendente),
                                         width=42, anchor="w", text_color="gray",
                                         font=ctk.CTkFont(family="Consolas", size=11, weight="bold"))
        self._eq_vel_txt.grid(row=0, column=2)
        ctk.CTkButton(vel_row, text="1x", width=34, height=20,
                      font=ctk.CTkFont(size=10, weight="bold"),
                      fg_color="#1f538d", hover_color="#3a7ec8",
                      command=self._vel_reset_1x).grid(row=0, column=3, padx=(4, 0))
        self._eq_bpm_lbl = ctk.CTkLabel(vel_row, text=self._txt_bpm_atual(), width=80,
                                         anchor="w", text_color="#4a9eff",
                                         font=ctk.CTkFont(size=11, weight="bold"))
        self._eq_bpm_lbl.grid(row=0, column=4, padx=(6, 0))
        # --- Pitch (transposição em semitons: NÃO muda a velocidade) ---
        # Pitch: MESMA estrutura de colunas da linha de Velocidade (sessão 26)
        # => os dois sliders ficam do mesmo tamanho e alinhados verticalmente.
        pitch_row = ctk.CTkFrame(win, fg_color="transparent")
        pitch_row.grid(row=r_vel + 2, column=0, columnspan=5,
                       padx=14, pady=(2, 2), sticky="ew")
        pitch_row.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(pitch_row, text="Pitch", width=64, anchor="e",
                     font=ctk.CTkFont(size=11)).grid(row=0, column=0, padx=(0, 6))
        self._eq_pitch_slider = ctk.CTkSlider(pitch_row, from_=-12, to=12,
                                              number_of_steps=24,
                                              command=self._pitch_mudou)
        self._eq_pitch_slider.set(self._pitch_pendente)
        self._eq_pitch_slider.grid(row=0, column=1, sticky="ew", padx=(0, 6))
        self._eq_pitch_txt = ctk.CTkLabel(pitch_row, text=f"{self._pitch_pendente:+.0f} st",
                                           width=42, anchor="w", text_color="gray",
                                           font=ctk.CTkFont(family="Consolas", size=11, weight="bold"))
        self._eq_pitch_txt.grid(row=0, column=2)
        ctk.CTkButton(pitch_row, text="0", width=34, height=20,
                      font=ctk.CTkFont(size=10, weight="bold"),
                      fg_color="#1f538d", hover_color="#3a7ec8",
                      command=self._pitch_reset_0).grid(row=0, column=3, padx=(4, 0))
        # Coluna 4 idêntica à da linha de velocidade (espaçador invisível) =>
        # larguras das colunas 0-4 batem entre as duas linhas.
        ctk.CTkLabel(pitch_row, text="", width=80).grid(row=0, column=4, padx=(6, 0))
        rodape = ctk.CTkFrame(win, fg_color="transparent")
        rodape.grid(row=r_vel + 3, column=0, columnspan=5,
                    padx=14, pady=(8, 12), sticky="ew")
        rodape.grid_columnconfigure(0, weight=1)
        ctk.CTkButton(rodape, text="Reset", width=90,
                      command=self._eq_reset).grid(row=0, column=0, sticky="w")
        ctk.CTkLabel(rodape, text="Aplica ao áudio ao soltar o slider",
                     text_color="gray", font=ctk.CTkFont(size=10)
                     ).grid(row=0, column=1, columnspan=2, sticky="e")
        self._habilitar_dropfiles(win)
        win.protocol("WM_DELETE_WINDOW", self._eq_fechar)

    def _eq_mudou(self, _valor=None):
        """Atualiza os textos de dB e agenda a aplicação (debounce 120 ms —
        curto o suficiente para parecer imediato ao soltar o slider)."""
        for r, lbl in enumerate(self._eq_lbls):
            try:
                lbl.configure(text=self._fmt_db(self._eq_sliders[r].get()))
            except Exception:
                pass
        if self._eq_aplicando_id is not None:
            try:
                self.after_cancel(self._eq_aplicando_id)
            except Exception:
                pass
        self._eq_aplicando_id = self.after(120, self._eq_aplicar)

    def _eq_aplicar(self):
        self._eq_aplicando_id = None
        if not self.player or not self.player.ativo:
            return
        try:
            ganhos = [float(s.get()) for s in self._eq_sliders]
            self._eq_ganhos_ult = ganhos
            # Caminho ASSÍNCRONO: a filtragem roda em thread de fundo e o
            # resultado é aplicado pelo _tick_player — a UI nunca trava.
            self.player.solicitar_eq(ganhos)
            n_atv = sum(1 for g in ganhos if abs(g) >= 1e-3)
            # Feedback imediato: muda para "aplicado" no _tick_player quando o
            # resultado do worker de fato chega (áudio já filtrado).
            self._eq_status(
                "⏳ Aplicando equalizador…" if n_atv
                else "⏳ Equalizador em 0 dB…")
        except Exception:
            pass

    def _eq_status(self, msg: str):
        """Feedback do EQ dentro da própria janela do Equalizador."""
        if self._eq_status_lbl is None:
            return
        try:
            if self._eq_status_lbl.winfo_exists():
                self._eq_status_lbl.configure(text=msg)
        except Exception:
            pass

    def _eq_reset(self):
        """Botão Reset (sessão 31): bandas voltam a 0 dB, velocidade a 1,0x
        e pitch a 0 st."""
        for s in self._eq_sliders:
            s.set(0)
        self._eq_mudou()  # CTk: slider.set() não dispara command => chamar aqui
        self._vel_mudou(0)    # velocidade volta a 1,0x
        self._pitch_mudou(0)  # pitch volta a 0 st

    def _estilizar_sliders_eq(self):
        """Pinta os SliderVertical das bandas com as cores do tema atual
        (bg = fundo real da janela do EQ; fg = azul de destaque)."""
        if not self._eq_sliders or self._eq_win is None:
            return
        light = self._tema_atual == "light"
        try:
            fg_win = self._eq_win.cget("fg_color")
            if isinstance(fg_win, (tuple, list)):
                bg = fg_win[0] if light else fg_win[1]
            else:
                bg = fg_win
        except Exception:
            bg = "gray92" if light else "gray14"
        trough = "#d0d7de" if light else "#3a3f4b"
        fg = "#0969da" if light else "#3B8ED0"
        for sl in self._eq_sliders:
            try:
                sl.configurar_cores(bg=bg, trough=trough, fg=fg)
            except Exception:
                pass

    def _eq_fechar(self):
        if self._eq_aplicando_id is not None:
            try:
                self.after_cancel(self._eq_aplicando_id)
            except Exception:
                pass
            self._eq_aplicando_id = None
        if self._eq_win is not None:
            try:
                self._eq_win.destroy()
            except Exception:
                pass
            self._eq_win = None
        # Janela fechada => referências dos controles inválidas
        self._eq_vel_slider = None
        self._eq_vel_txt = None
        self._eq_bpm_lbl = None
        self._eq_pitch_slider = None
        self._eq_pitch_txt = None
        self._eq_status_lbl = None

    def _eq_reset_ui(self):
        """Nova música => sliders da janela de EQ voltam a 0 dB (se aberta)."""
        if self._eq_win is None:
            return
        try:
            if self._eq_win.winfo_exists():
                for s in self._eq_sliders:
                    s.set(0)
                for lbl in self._eq_lbls:
                    lbl.configure(text=self._fmt_db(0))
        except Exception:
            pass

    @staticmethod
    def _fmt_db(v: float) -> str:
        return f"{v:+.1f}".replace(".", ",") + " dB"

    # ---------------- metrônomo ----------------
    def _abrir_metronomo(self):
        """Janela de configuração do metrônomo: BPM (40–240), volume e
        iniciar/parar. As batidas tocam JUNTO com a música em reprodução
        (grade em tempo de música => acompanha o slider de velocidade)."""
        if self._met_win is not None:
            try:
                if self._met_win.winfo_exists():
                    self._met_win.lift()
                    return
            except Exception:
                pass
        win = ctk.CTkToplevel(self)
        self._met_win = win
        self._aplicar_icone_em(win)
        win.title("🥁  Metrônomo")
        win.resizable(False, False)
        win.transient(self)
        win.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(win, text="Metrônomo",
                     font=ctk.CTkFont(size=14, weight="bold")
                     ).grid(row=0, column=0, columnspan=3, padx=14, pady=(12, 4), sticky="w")
        # Sessão 31: o metrônomo NÃO tem mais controle de BPM — ele segue
        # SEMPRE o BPM da música em reprodução (× a velocidade do Equalizador).
        self._met_info_lbl = ctk.CTkLabel(win, text=self._met_txt_sync(),
                                           text_color="gray", font=ctk.CTkFont(size=11))
        self._met_info_lbl.grid(row=1, column=0, columnspan=3, padx=14,
                                pady=(0, 6), sticky="w")
        # Compasso/acento (sessão 29): combobox com os tipos de compasso;
        # a acentuação das batidas segue o compasso escolhido.
        ctk.CTkLabel(win, text="Compasso", width=64, anchor="e",
                     font=ctk.CTkFont(size=11)).grid(
            row=2, column=0, padx=(14, 6), pady=4, sticky="e")
        self._met_compasso_cb = ctk.CTkOptionMenu(win, values=list(COMPASSOS.keys()),
                                                  command=self._met_compasso_mudou)
        self._met_compasso_cb.set(self._met_compasso)
        self._met_compasso_cb.grid(row=2, column=1, padx=6, pady=4, sticky="w")
        # Volume
        ctk.CTkLabel(win, text="Volume", width=64, anchor="e",
                     font=ctk.CTkFont(size=11)).grid(
            row=3, column=0, padx=(14, 6), pady=4, sticky="e")
        met_vol = ctk.CTkSlider(win, from_=0, to=1, command=self._met_vol_mudou)
        met_vol.set(self._met_vol)
        met_vol.grid(row=3, column=1, padx=6, pady=4, sticky="ew")
        self._met_vol_lbl = ctk.CTkLabel(win, text=f"{int(round(self._met_vol * 100))}%",
                                          width=80, anchor="w", text_color="gray",
                                          font=ctk.CTkFont(family="Consolas", size=11, weight="bold"))
        self._met_vol_lbl.grid(row=3, column=2, padx=(6, 14), pady=4, sticky="w")
        # Iniciar/parar + dica
        rodape = ctk.CTkFrame(win, fg_color="transparent")
        rodape.grid(row=4, column=0, columnspan=3, padx=14, pady=(10, 12), sticky="ew")
        rodape.grid_columnconfigure(0, weight=1)
        self._met_btn = ctk.CTkButton(rodape, text="▶  Iniciar", width=110,
                                       fg_color="#1f538d", hover_color="#3a7ec8",
                                       command=self._met_alternar)
        self._met_btn.grid(row=0, column=0, sticky="w")
        ctk.CTkLabel(rodape, text="As batidas seguem o BPM da música e a velocidade do Equalizador",
                     text_color="gray", font=ctk.CTkFont(size=10)
                     ).grid(row=0, column=1, columnspan=2, sticky="e")
        self._habilitar_dropfiles(win)
        win.protocol("WM_DELETE_WINDOW", self._met_fechar)

    def _met_compasso_mudou(self, nome: str):
        """Combobox de compasso: muda a acentuação das batidas ao vivo."""
        self._met_compasso = nome if nome in COMPASSOS else "4/4"
        self._met_reanc = True  # nova grade de acentos => recomeça do instante atual

    def _met_vol_mudou(self, v):
        self._met_vol = max(0.0, min(1.0, float(v)))
        try:
            self._met_vol_lbl.configure(text=f"{int(round(self._met_vol * 100))}%")
        except Exception:
            pass

    def _met_alternar(self):
        if self._met_ativo:
            self._met_parar()
        else:
            self._met_iniciar()

    def _met_iniciar(self):
        if self._met_ativo:
            return
        if not self._bpm_base:
            self.status_var.set("⚠️  Abra uma música primeiro: o metrônomo "
                               "sincroniza com o BPM dela.")
            return
        self._met_bpm = self._bpm_base  # grade sempre no BPM da música atual
        _timer_precisao(True)  # sleep() ~15,6 ms => ~1 ms (Windows)
        # Sons de clique: agudo a cada 4 tempos (acento), grave nos demais.
        # Regenerados a cada início => sempre no formato atual do mixer.
        p = self.player
        if p is not None:
            try:
                self._met_snd_norm = p.criar_clique(1000)
                self._met_snd_accent = p.criar_clique(1500)
            except Exception:
                pass
        self._met_ativo = True
        self._met_reanc = True
        if self._met_btn is not None:
            try:
                self._met_btn.configure(text="⏹  Parar", fg_color="#8a2f2f",
                                        hover_color="#6e2525")
            except Exception:
                pass
        if self._met_thread is None or not self._met_thread.is_alive():
            self._met_thread = threading.Thread(target=self._met_loop, daemon=True)
            self._met_thread.start()

    def _met_parar(self):
        self._met_ativo = False
        _timer_precisao(False)
        if self._met_btn is not None:
            try:
                self._met_btn.configure(text="▶  Iniciar", fg_color="#1f538d",
                                        hover_color="#3a7ec8")
            except Exception:
                pass

    def _met_loop(self):
        """Grade de batidas em TEMPO DE MÚSICA: o beat n toca no instante
        musical n*(60/BPM). Com a música tocando, o grade é convertido para
        tempo real (perf_counter) pela velocidade atual; sem música, roda em
        tempo real puro. Re-ancora quando o estado da música muda
        (_versao_sync) ou quando o BPM muda."""
        import math
        v_prev = None
        toc_prev = None
        while self._met_ativo:
            p = self.player
            v = int(getattr(p, "_versao_sync", 0)) if p is not None else 0
            tocando = bool(p is not None and p.tocando)
            if self._met_reanc or v != v_prev or tocando != toc_prev:
                self._met_reanc = False
                v_prev = v
                toc_prev = tocando
                if tocando and p is not None:
                    self._met_anc_r = time.perf_counter()
                    self._met_anc_m = p.posicao()
                    self._met_ratio = max(0.05, p.velocidade)
                    bd = 60.0 / max(1.0, float(self._met_bpm))
                    self._met_prox = max(0, int(math.ceil(self._met_anc_m / bd)))
                else:
                    # Música parada: metrônomo em tempo real puro
                    self._met_anc_r = time.perf_counter()
                    self._met_anc_m = 0.0
                    self._met_ratio = 1.0
                    self._met_prox = 0
            bd = 60.0 / max(1.0, float(self._met_bpm))
            t_real = self._met_anc_r + (self._met_prox * bd - self._met_anc_m) / self._met_ratio
            # Espera até a batida com precisão de ~1 ms (sessão 26): o
            # sleep() do Windows tem resolução de ~15,6 ms por padrão (era
            # daí o "pequeno delay"). Dormimos até ~1,5 ms antes do alvo e
            # finalizamos com busy-wait (≤ ~1,5 ms de CPU por batida).
            while self._met_ativo:
                if self._met_reanc:
                    break
                restante = t_real - time.perf_counter()
                if restante <= 0.0015:
                    break
                if restante > 0.004:
                    time.sleep(min(restante - 0.0015, 0.2))
            while (self._met_ativo and not self._met_reanc
                   and time.perf_counter() < t_real):
                pass
            if not self._met_ativo:
                break
            # Atraso grande (>250 ms): pula o grade para não atropelar
            if t_real - time.perf_counter() < -0.25:
                agora_m = (self._met_anc_m +
                           (time.perf_counter() - self._met_anc_r) * self._met_ratio)
                self._met_prox = max(self._met_prox, int(math.ceil(agora_m / bd)))
                continue
            # Acentuação conforme o compasso escolhido (sessão 29): o acento
            # cai nos índices marcados de cada compasso (4/4 => 1º tempo; 6/8
            # => 1º e 4º tempo, etc.).
            beats, accents = COMPASSOS.get(self._met_compasso, (4, (0,)))
            accent = ((self._met_prox % beats) in accents)
            snd = self._met_snd_accent if accent else self._met_snd_norm
            self._met_tocar(snd)
            self._met_prox += 1

    def _met_tocar(self, snd):
        p = self.player
        if p is not None:
            try:
                p.tocar_clique(snd, self._met_vol)
            except Exception:
                pass

    def _met_fechar(self):
        self._met_parar()
        if self._met_win is not None:
            try:
                self._met_win.destroy()
            except Exception:
                pass
            self._met_win = None
        self._met_info_lbl = None
        self._met_vol_lbl = None
        self._met_btn = None


class _QueueWriter:
    """Objeto file-like que manda cada linha escrita para um callback."""

    def __init__(self, callback):
        self.callback = callback
        self._buffer = ""

    def write(self, s):
        if not s:
            return
        self._buffer += s.replace("\r", "\n")
        # tqdm usa "\r" para atualizar a mesma linha; normalizando para "\n"
        # o % chega em tempo real ao _log, que alimenta a barra de progresso.
        while "\n" in self._buffer:
            linha, self._buffer = self._buffer.split("\n", 1)
            linha = linha.strip()
            if linha:
                self.callback(linha)
        return len(s)

    def flush(self):
        if self._buffer.strip():
            self.callback(self._buffer.strip())
        self._buffer = ""


def _teste_headless(argv):
    """Modo de teste automatizado do executável (uso interno/diagnóstico).

    Uso: StemSeparator.exe --teste-headless <entrada> [saida] [modelo]
    Grava o resultado em teste_headless_resultado.txt ao lado do exe.
    """
    entrada = argv[0]
    saida = argv[1] if len(argv) > 1 else os.path.join(os.path.dirname(sys.executable), "saida_headless")
    modelo = argv[2] if len(argv) > 2 else "htdemucs"
    os.makedirs(saida, exist_ok=True)
    log_path = os.path.join(os.path.dirname(sys.executable), "teste_headless_resultado.txt")
    linhas = []
    try:
        import demucs.separate
        args = ["-n", modelo, "-o", saida, "--filename", "{stem}.{ext}", "-d", "cpu", entrada]
        demucs.separate.main(args)
        wavs = [f for r, _, fs in os.walk(saida) for f in fs if f.lower().endswith(".wav")]
        linhas.append("OK: %d stems gerados: %s" % (len(wavs), sorted(wavs)))
        try:
            linhas.append("BPM entrada: %d" % audio_utils.estimar_bpm(entrada))
        except Exception as e:
            linhas.append("BPM ERRO: %s" % e)
    except Exception as e:
        linhas.append("ERRO: %s: %s" % (type(e).__name__, e))
        linhas.append(traceback.format_exc())
    with open(log_path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(linhas))


def _separar_bg_cli(argv):
    """Modo oculto do executável (sessão 31): roda a separação e sai.

    argv = [entrada, saida, modelo, disp]. O progresso (tqdm) sai no
    stdout/stderr, que o processo pai lê para alimentar a barra.
    Rodar como processo_filho permite que o botão \"Cancelar\" do app
    realmente interrompa a conversão no meio (proc.terminate())."""
    entrada = argv[0]
    saida = argv[1] if len(argv) > 1 else os.path.join(os.getcwd(), "saida")
    modelo = argv[2] if len(argv) > 2 else "htdemucs"
    disp = argv[3] if len(argv) > 3 else ""
    os.makedirs(saida, exist_ok=True)
    import demucs.separate
    args = ["-n", modelo, "-o", saida, "--filename", "{stem}.{ext}"]
    if disp == "Somente CPU":
        args += ["-d", "cpu"]
    args.append(entrada)
    demucs.separate.main(args)


def main():
    if len(sys.argv) >= 2 and sys.argv[1] == "--teste-headless":
        _teste_headless(sys.argv[2:])
        return
    if len(sys.argv) >= 2 and sys.argv[1] == "--separar-bg":
        try:
            _separar_bg_cli(sys.argv[2:])
        except SystemExit:
            raise
        except BaseException:
            traceback.print_exc()
            sys.exit(1)
        return
    app = App()

    def encerrar():
        try:
            if app.player:
                app.player.parar()
        except Exception:
            pass
        app.destroy()

    app.protocol("WM_DELETE_WINDOW", encerrar)
    app.mainloop()


if __name__ == "__main__":
    main()