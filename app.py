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
import os
import re
import sys
import threading
import contextlib
import traceback
import time

import customtkinter as ctk

import audio_utils
from player import Player
from waveform_canvas import WaveformArea

# ----------------------------------------------------------------------
# Configuração
# ----------------------------------------------------------------------
MODELOS = {
    "HTDemucs — 4 stems (bateria, baixo, voz, outros)  [recomendado]": "htdemucs",
    "HTDemucs 6S — 6 stems (+ guitarra, piano)": "htdemucs_6s",
}
FORMATOS_SUPORTADOS = [
    ("Arquivos de áudio", "*.mp3;*.wav;*.flac;*.ogg;*.m4a;*.aac;*.wma"),
    ("Todos os arquivos", "*.*"),
]
DISPOSITIVOS = ["Automático", "Somente CPU", "GPU NVIDIA (CUDA)"]

# Regex para extrair a porcentagem das barras de progresso do Demucs/tqdm,
# ex.: " 45%|####     | 5.3/11.7 [00:00<00:01, ...]"
_RE_PROG = re.compile(r"(\d{1,3})%")

ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")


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

        self.thread_sep = None
        self.arquivo_entrada = ctk.StringVar(value="")
        self.pasta_saida = ctk.StringVar(value="")
        self.modelo_lbl = ctk.StringVar(value=list(MODELOS.keys())[0])
        self.dispositivo_lbl = ctk.StringVar(value=DISPOSITIVOS[0])
        self.som_voz = ctk.BooleanVar(value=False)
        self.status_var = ctk.StringVar(value="Pronto. Selecione um arquivo de áudio.")
        self.tempo_lbl = ctk.StringVar(value="00:00 / 00:00")
        self.faixa_lbl = ctk.StringVar(value="—")

        # stems carregados: lista de dicts {nome, caminho, var_incluir, cat}
        self.stems: list[dict] = []
        self._pausado_ui = False
        self._pasta_custom = False  # usuário escolheu a pasta manualmente?

        self._montar_ui()
        self._aplicar_icone_janela()
        threading.Thread(target=self._info_hardware, daemon=True).start()
        self.after(100, self._tick_player)

    # ---------------- UI ----------------
    def _montar_ui(self):
        self.grid_columnconfigure(0, weight=1)
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(1, weight=3)
        self.grid_rowconfigure(2, weight=2)
        self.grid_rowconfigure(3, weight=0)

        # --- Cabeçalho ---
        header = ctk.CTkFrame(self, corner_radius=0)
        header.grid(row=0, column=0, columnspan=2, sticky="ew")
        header.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            header, text="🎛️  Stem Separator", font=ctk.CTkFont(size=22, weight="bold")
        ).grid(row=0, column=0, padx=20, pady=(14, 2), sticky="w")
        ctk.CTkLabel(
            header,
            text="Separe vocals, bateria, baixo e outros instrumentos com IA (Demucs). "
                 "Funciona em qualquer PC — com GPU NVIDIA é muito mais rápido.",
            text_color="gray",
        ).grid(row=1, column=0, padx=20, pady=(0, 14), sticky="w")
        self.lbl_hw = ctk.CTkLabel(header, text="Hardware: …", text_color="gray", anchor="e")
        self.lbl_hw.grid(row=0, column=1, padx=20, sticky="e")

        # --- Painel esquerdo: entrada e opções ---
        painel_esq = ctk.CTkFrame(self)
        painel_esq.grid(row=1, column=0, sticky="nsew", padx=(16, 8), pady=8)
        painel_esq.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(painel_esq, text="Arquivo de entrada", font=ctk.CTkFont(weight="bold")).grid(
            row=0, column=0, columnspan=3, padx=14, pady=(14, 2), sticky="w")
        ctk.CTkEntry(painel_esq, textvariable=self.arquivo_entrada).grid(
            row=1, column=0, padx=(14, 8), pady=4, sticky="ew")
        ctk.CTkButton(painel_esq, text="Procurar…", width=100, command=self._escolher_arquivo).grid(
            row=1, column=1, padx=(0, 8), pady=4)
        ctk.CTkButton(painel_esq, text="Abrir pasta", width=100, command=self._abrir_pasta_entrada).grid(
            row=1, column=2, padx=(0, 14), pady=4)

        ctk.CTkLabel(painel_esq, text="Pasta de saída (stems separados)", font=ctk.CTkFont(weight="bold")).grid(
            row=2, column=0, columnspan=3, padx=14, pady=(12, 2), sticky="w")
        ctk.CTkEntry(painel_esq, textvariable=self.pasta_saida).grid(
            row=3, column=0, padx=(14, 8), pady=4, sticky="ew")
        ctk.CTkButton(painel_esq, text="Procurar…", width=100, command=self._escolher_pasta).grid(
            row=3, column=1, padx=(0, 8), pady=4)
        ctk.CTkButton(painel_esq, text="Abrir pasta", width=100, command=self._abrir_pasta_saida).grid(
            row=3, column=2, padx=(0, 14), pady=4)

        # --- Opções ---
        opcoes = ctk.CTkFrame(painel_esq, fg_color="transparent")
        opcoes.grid(row=4, column=0, columnspan=3, sticky="ew", padx=14, pady=12)
        opcoes.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(opcoes, text="Modelo de IA:").grid(row=0, column=0, sticky="w", pady=4)
        ctk.CTkOptionMenu(opcoes, variable=self.modelo_lbl, values=list(MODELOS.keys()),
                          command=self._modelo_mudou).grid(
            row=0, column=1, columnspan=3, sticky="ew", padx=(10, 0), pady=4)

        ctk.CTkLabel(opcoes, text="Dispositivo:").grid(row=1, column=0, sticky="w", pady=4)
        ctk.CTkOptionMenu(opcoes, variable=self.dispositivo_lbl, values=DISPOSITIVOS).grid(
            row=1, column=1, columnspan=3, sticky="ew", padx=(10, 0), pady=4)

        ctk.CTkCheckBox(
            opcoes, text="Separar apenas vocais vs. resto (2 stems)",
            variable=self.som_voz,
        ).grid(row=2, column=0, columnspan=3, sticky="w", pady=(8, 4))

        self.btn_separar = ctk.CTkButton(
            painel_esq, text="🚀  Separar Stems",
            font=ctk.CTkFont(size=16, weight="bold"), height=44,
            command=self._iniciar_separacao,
        )
        self.btn_separar.grid(row=5, column=0, columnspan=3, sticky="ew", padx=14, pady=(4, 6))

        # Container da barra de progresso (grossa) + rótulo de % sobreposto no centro
        prog_frame = ctk.CTkFrame(painel_esq, fg_color="transparent")
        prog_frame.grid(row=6, column=0, columnspan=3, sticky="ew", padx=14, pady=(0, 6))
        prog_frame.grid_columnconfigure(0, weight=1)
        self.progresso = ctk.CTkProgressBar(prog_frame, height=30, progress_color="#3B8ED0")
        self.progresso.set(0)
        self.progresso.grid(row=0, column=0, sticky="ew", padx=0, pady=6)
        self.lbl_pct = ctk.CTkLabel(prog_frame, text="", fg_color="transparent",
                                     text_color="#ffffff", font=ctk.CTkFont(size=13, weight="bold"))
        self.lbl_pct.place(relx=0.5, rely=0.5, anchor="center")

        self.lbl_status = ctk.CTkLabel(painel_esq, textvariable=self.status_var, anchor="w",
                                        wraplength=560, justify="left")
        self.lbl_status.grid(row=7, column=0, columnspan=3, sticky="ew", padx=14, pady=(0, 14))

        # --- Painel direito: stems + presets ---
        painel_dir = ctk.CTkFrame(self)
        painel_dir.grid(row=1, column=1, rowspan=2, sticky="nsew", padx=(8, 16), pady=8)
        painel_dir.grid_columnconfigure(0, weight=1)
        painel_dir.grid_rowconfigure(1, weight=1)

        ctk.CTkLabel(painel_dir, text="🎧  Stems separados", font=ctk.CTkFont(size=16, weight="bold")).grid(
            row=0, column=0, sticky="w", padx=14, pady=(14, 4))

        self.frame_stems = ctk.CTkScrollableFrame(painel_dir)
        self.frame_stems.grid(row=1, column=0, sticky="nsew", padx=14, pady=4)

        # Botões de mix
        presets = ctk.CTkFrame(painel_dir, fg_color="transparent")
        presets.grid(row=2, column=0, sticky="ew", padx=14, pady=(8, 4))
        presets.grid_columnconfigure((0, 1), weight=1)
        ctk.CTkLabel(
            presets,
            text="Marque os stems que deseja REMOVER (a onda deles fica reta):",
            text_color="gray", font=ctk.CTkFont(size=11),
        ).grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 4))
        ctk.CTkButton(presets, text="🔊  Mix completo (todos)", command=self._mix_todos).grid(
            row=1, column=0, sticky="ew", padx=(0, 4), pady=4)
        ctk.CTkButton(presets, text="🗑️  Remover selecionados", command=self._mix_remover_marcados).grid(
            row=1, column=1, sticky="ew", padx=(4, 0), pady=4)

        # --- Barra inferior: player completo ---
        player_bar = ctk.CTkFrame(self)
        player_bar.grid(row=3, column=0, columnspan=2, sticky="ew", padx=16, pady=(8, 16))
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

        self.wave = WaveformArea(player_bar, on_seek=self._seek,
                                  bg="#181a20", height=72)
        self.wave.grid(row=0, column=4, sticky="nsew", padx=8, pady=10)
        player_bar.grid_rowconfigure(0, weight=1)

        vol = ctk.CTkFrame(player_bar, fg_color="transparent", width=150)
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
        if self.player is None:
            self._log("AVISO: nenhum dispositivo de áudio disponível; reprodução desativada.")

    # ---------------- ações: arquivos ----------------
    def _escolher_arquivo(self):
        from tkinter import filedialog
        path = filedialog.askopenfilename(title="Escolha o arquivo de áudio", filetypes=FORMATOS_SUPORTADOS)
        if path:
            self.arquivo_entrada.set(path)
            self._pasta_custom = False
            self.pasta_saida.set(pasta_saida_padrao(path, MODELOS[self.modelo_lbl.get()]))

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

    def _log(self, msg: str):
        """Substitui o antigo campo de log: extrai % de progresso do Demucs
        e mostra erros no status. Chamado de threads de fundo."""
        m = _RE_PROG.search(msg)
        if m:
            pct = int(m.group(1))
            self.after(0, self._set_progresso, pct / 100.0)
        if "erro" in msg.lower() or "error" in msg.lower() or "traceback" in msg.lower():
            self.after(0, lambda: self.status_var.set(f"❌ {msg[:180]}"))

    def _set_progresso(self, frac: float):
        frac = max(0.0, min(1.0, frac))
        self.progresso.set(frac)
        self.lbl_pct.configure(text=f"{frac * 100:.0f}%")

    def _aplicar_icone_janela(self):
        """Aplica o ícone gerado (icone.ico) à janela/barra de título."""
        icone = os.path.join(dir_base(), "icone.ico")
        if not os.path.exists(icone):
            try:
                _atalho_mod.gerar_icone(icone)
            except Exception:
                return
        try:
            self.iconbitmap(icone)  # barra de título (Windows)
        except Exception:
            try:
                from PIL import Image, ImageTk
                img = ImageTk.PhotoImage(file=icone)
                self.iconphoto(True, img)
            except Exception:
                pass

    def _info_hardware(self):
        ok, nome = detectar_gpu_torch()
        if ok:
            txt = f"🖥️ GPU NVIDIA: {nome}"
            self._log(f"GPU detectada: {nome} — separação acelerada (CUDA).")
        else:
            txt = "🖥️ CPU (sem GPU CUDA — PCs sem GPU e GPUs AMD usam CPU)"
            self._log("Sem GPU CUDA disponível: a separação rodará em CPU (mais lenta).")
        self.after(0, lambda: self.lbl_hw.configure(text=txt))

    # ---------------- separação ----------------
    def _iniciar_separacao(self):
        entrada = self.arquivo_entrada.get().strip()
        if not entrada or not os.path.isfile(entrada):
            self.status_var.set("⚠️  Escolha um arquivo de áudio válido primeiro.")
            return
        if self.thread_sep and self.thread_sep.is_alive():
            self.status_var.set("⏳ Separação já em andamento…")
            return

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

        self.btn_separar.configure(state="disabled", text="Separando… aguarde")
        self.progresso.set(0)
        self.status_var.set("Carregando música e preparando separação…")
        self._limpar_stems()

        self.thread_sep = threading.Thread(
            target=self._separar_bg, args=(entrada, saida, modelo, self.som_voz.get(), disp),
            daemon=True,
        )
        self.thread_sep.start()

    def _separar_bg(self, entrada, saida, modelo, som_voz, disp):
        try:
            import demucs.separate
            args = ["-n", modelo, "-o", saida, "--filename", "{stem}.{ext}"]
            if disp == "Somente CPU":
                args += ["-d", "cpu"]
            if som_voz:
                args += ["--two-stems", "vocals"]
            args.append(entrada)

            self._log(f"— Separando com modelo {modelo} (dispositivo: {disp}) …")
            with contextlib.redirect_stdout(_QueueWriter(self._log)), \
                 contextlib.redirect_stderr(_QueueWriter(self._log)):
                demucs.separate.main(args)

            stems = []
            for raiz, _, arquivos in os.walk(saida):
                for f in arquivos:
                    if f.lower().endswith(".wav"):
                        stems.append((os.path.splitext(f)[0], os.path.join(raiz, f)))
            stems.sort(key=lambda x: x[0])
            self.after(0, self._separacao_ok, stems, saida)
        except Exception as e:
            self._log("ERRO: " + str(e))
            self._log(traceback.format_exc())
            self.after(0, self._separacao_erro, str(e))

    def _separacao_ok(self, stems, pasta):
        self.btn_separar.configure(state="normal", text="🚀  Separar Stems")
        self.progresso.set(1)
        self._limpar_stems()
        if not stems:
            self.status_var.set("⚠️  Nenhum stem encontrado.")
            return
        for nome, caminho in stems:
            self._adicionar_stem(nome, caminho)
        self.status_var.set(f"✅ Concluído! {len(stems)} stem(s) em: {pasta}")
        self._log(f"Stems gerados: {', '.join(n for n, _ in stems)}")
        self._log("Dica: marque um stem para removê-lo do mix (a onda fica reta) e use os dois botões de mix.")

    def _separacao_erro(self, msg):
        self.btn_separar.configure(state="normal", text="🚀  Separar Stems")
        self.status_var.set(f"❌ Erro: {msg}")

    def _limpar_stems(self):
        for w in self.frame_stems.winfo_children():
            w.destroy()
        self.stems = []

    def _adicionar_stem(self, nome: str, caminho: str):
        var = ctk.BooleanVar(value=False)  # marcado = REMOVER do mix
        cat = audio_utils.classificar_stem(nome)
        stem = {"nome": nome, "caminho": caminho, "var": var, "cat": cat, "wave": None}
        self.stems.append(stem)

        linha = ctk.CTkFrame(self.frame_stems)
        linha.grid(sticky="ew", padx=4, pady=4)
        linha.grid_columnconfigure(2, weight=1)

        ctk.CTkCheckBox(linha, text="", variable=var, width=18,
                        command=lambda s=stem: self._alternar_mudo(s)).grid(
            row=0, column=0, padx=(8, 0), pady=8)
        ctk.CTkLabel(linha, text=f"🎵 {nome}\n({cat})", font=ctk.CTkFont(size=12), justify="left").grid(
            row=0, column=1, padx=6, pady=8, sticky="w")
        wave = WaveformArea(linha, bg="#181a20", height=48, on_seek=self._seek)
        wave.grid(row=0, column=2, sticky="nsew", padx=4, pady=6)
        stem["wave"] = wave
        ctk.CTkButton(linha, text="▶", width=40,
                      command=lambda c=caminho, n=nome: self._tocar_stem(c, n)).grid(
            row=0, column=3, padx=4, pady=8)
        ctk.CTkButton(linha, text="📁", width=40,
                      command=lambda c=caminho: os.startfile(os.path.dirname(c))).grid(
            row=0, column=4, padx=(0, 8), pady=8)
        # Calcula os picos em segundo plano para não travar a UI
        threading.Thread(target=self._carregar_wave_bg, args=(caminho, wave), daemon=True).start()

    def _carregar_wave_bg(self, caminho: str, wave):
        """Calcula os picos do arquivo em thread e desenha na UI via after()."""
        try:
            from audio_utils import calcular_picos
            mins, maxs, dur = calcular_picos(caminho, 800)
            self.after(0, lambda: wave.carregar_dados(mins, maxs, dur))
        except Exception:
            pass

    def _alternar_mudo(self, stem: dict):
        """Mostra/esconde a ondulação do waveform conforme o checkbox (remover)."""
        if stem.get("wave") is not None:
            stem["wave"].definir_mudo(stem["var"].get())

    # ---------------- player ----------------
    def _tocar_stem(self, caminho: str, nome: str):
        if not self.player:
            self.status_var.set("⚠️ Sem dispositivo de áudio.")
            return
        try:
            self.player.tocar(caminho)
            self._track_atual = caminho
            self.faixa_lbl.set(f"▶ {nome}")
            self.status_var.set(f"🔊 Tocando: {os.path.basename(caminho)}")
            self.wave.carregar(caminho)
            self.btn_play.configure(text="⏸")
        except Exception as e:
            self.status_var.set(f"❌ Erro ao tocar: {e}")

    def _play_pause(self):
        if not self.player:
            self.status_var.set("⚠️ Sem dispositivo de áudio.")
            return
        p = self.player
        if p.tocando:
            p.pausar()
            self.btn_play.configure(text="▶")
        elif p.ativo:
            p.retomar()
            self.btn_play.configure(text="⏸")
        elif self.arquivo_entrada.get().strip():
            self.status_var.set("⏹ Nada carregado — separe um arquivo ou aguarde.")

    def _parar(self):
        if self.player:
            self.player.parar()
        self.btn_play.configure(text="▶")
        self.tempo_lbl.set("00:00 / 00:00")
        self.wave.limpar()
        for s in self.stems:  # reseta a linha de posição em todos os waveforms
            if s.get("wave") is not None:
                s["wave"].resetar_posicao()
        self.faixa_lbl.set("—")

    def _seek(self, seg: float):
        if self.player and self.player.ativo:
            self.player.seek(seg)
            self.btn_play.configure(text="⏸")

    def _tick_player(self):
        """Atualiza tempo/waveform ~10x por segundo."""
        p = self.player
        if p and p.ativo:
            pos = p.posicao()
            dur = p.duracao
            self.tempo_lbl.set(f"{fmt_tempo(pos)} / {fmt_tempo(dur) if dur > 0 else '--:--'}")
            self.wave.atualizar_posicao(pos)
            for s in self.stems:  # cliques em qualquer waveform buscam tudo junto
                if s.get("wave") is not None:
                    s["wave"].atualizar_posicao(pos)
            if dur > 0 and pos >= dur - 0.05 and not p.tocando:
                self.btn_play.configure(text="▶")
        self.after(100, self._tick_player)

    # ---------------- mixes / presets ----------------
    def _mixar_e_tocar(self, caminhos: list, nome_mix: str):
        if not caminhos:
            self.status_var.set("⚠️ Nenhum stem para mixar.")
            return
        saida = self.pasta_saida.get().strip() or os.path.dirname(caminhos[0])
        os.makedirs(saida, exist_ok=True)
        destino = os.path.join(saida, nome_mix)
        try:
            t0 = time.time()
            audio_utils.gerar_mix(caminhos, destino)
            self._log(f"Mix '{nome_mix}' gerado em {time.time() - t0:.2f}s")
            self.status_var.set(f"✅ Mix gerado: {destino}")
            self._tocar_stem(destino, os.path.splitext(nome_mix)[0])
        except Exception as e:
            self.status_var.set(f"❌ Erro ao mixar: {e}")
            self._log("ERRO ao mixar: " + str(e))

    def _mix_remover_marcados(self):
        """Mix de todos os stems NÃO marcados (marcados = removidos)."""
        incluidos = [s["caminho"] for s in self.stems if not s["var"].get()]
        removidos = [s["nome"] for s in self.stems if s["var"].get()]
        if not incluidos:
            self.status_var.set("⚠️ Todos os stems estão marcados para remover — nada para mixar.")
            return
        nome = "MIX_sem_" + "_".join(removidos[:2]) + ".wav" if len(removidos) <= 2 else "MIX_personalizado.wav"
        self._mixar_e_tocar(incluidos, nome)

    def _mix_todos(self):
        incluidos = [s["caminho"] for s in self.stems]
        self._mixar_e_tocar(incluidos, "MIX_completo.wav")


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
    except Exception as e:
        linhas.append("ERRO: %s: %s" % (type(e).__name__, e))
        linhas.append(traceback.format_exc())
    with open(log_path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(linhas))


def main():
    if len(sys.argv) >= 2 and sys.argv[1] == "--teste-headless":
        _teste_headless(sys.argv[2:])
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