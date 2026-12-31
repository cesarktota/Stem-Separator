# -*- coding: utf-8 -*-
"""
Canvas de waveform estilo Audacity para o Stem Separator.

Desenha a forma de onda do arquivo carregado (barras min/max por bloco),
com trecho já tocado em cor de destaque, linha de posição com brilho/glow
e clique/arraste para seek. Usa tkinter puro embutido no CustomTkinter.

Sincronia: TODOS os waveforms da tela recebem a MESMA fração (0..1) do
tick do player, e a largura da coluna de rótulo de cada linha de stem é
fixa (no app.py), então os canvases têm sempre a mesma largura — as
linhas de posição ficam perfeitamente alinhadas entre stems.

Paleta de cores: define_paleta() permite alternar claro/escuro; cada
canvas relê as cores a cada desenho.
"""
import ctypes
import io
import os
import sys
import tkinter as tk

N_COLUNAS = 800  # número fixo de blocos do waveform (barras escalam com a largura)
CAPA_ALPHA = 0.22  # opacidade da capa do MP3 usada como marca d'água

# Cor-chave usada para "vidrar" widgets (janela layered do Windows): os
# pixels com essa cor ficam VERDADEIRAMENTE transparentes (click-through),
# revelando a camada de trás (onde mora a capa única do painel).
#
# IMPORTANTE: a cor-chave acompanha a cor de fundo do TEMA (cor_vidro()).
# O anti-aliasing de textos/controles mescla a cor do conteúdo com o fundo;
# se o fundo fosse uma cor fora da paleta (ex.: magenta), as bordas dos
# textos ficariam com franja rosa. Com fundo = cor do tema, o anti-aliasing
# produz exatamente os pixels normais de texto e a franja desaparece.
_VIDRO = {"hex": "#181a20", "ref": 0x00201A18}  # padrão = bg do tema escuro
_GWL_EXSTYLE = -20
_WS_EX_LAYERED = 0x00080000
_LWA_COLORKEY = 0x00000001


def cor_vidro() -> str:
    """Cor-chave atual (sempre igual ao fundo do tema)."""
    return _VIDRO["hex"]


def _hex_para_colorref(h: str) -> int:
    h = h.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return (b << 16) | (g << 8) | r  # COLORREF = 0x00BBGGRR


def definir_cor_vidro(h: str) -> None:
    """Atualiza a cor-chave (chamado por define_paleta ao trocar de tema)."""
    _VIDRO["hex"] = h
    _VIDRO["ref"] = _hex_para_colorref(h)


def tornar_vidrado(widget) -> bool:
    """Aplica transparência por color-key (Windows) ao HWND do widget.
    Retorna True se aplicou. Em não-Windows ou falha, retorna False (o app
    então mantém o fundo opaco — degradação silenciosa)."""
    if not sys.platform.startswith("win"):
        return False
    try:
        user32 = ctypes.windll.user32
        hwnd = widget.winfo_id()
        estilo = user32.GetWindowLongW(hwnd, _GWL_EXSTYLE)
        user32.SetWindowLongW(hwnd, _GWL_EXSTYLE, estilo | _WS_EX_LAYERED)
        user32.SetLayeredWindowAttributes(hwnd, _VIDRO["ref"], 0, _LWA_COLORKEY)
        return True
    except Exception:
        return False

# Paleta ativa (o app ajusta ao trocar de tema com define_paleta())
_PALETA = {
    "bg": "#181a20",
    "barra": "#3d4351",
    "tocado": "#3B8ED0",
    "linha": "#f5a623",
    "glow": "#7a5210",     # halo atrás da linha de posição (simula brilho)
    "mudo": "#3a3f4b",
    "placeholder": "#5a5f6c",
    "outline": "#454c5c",  # borda da caixa do waveform (separa da capa)
}


def define_paleta(**kw):
    """Atualiza as cores do tema para todos os waveforms (chame e redesenhe)."""
    _PALETA.update(kw)
    if "bg" in kw:
        # A cor-chave do "vidro" segue o fundo do tema (sem franja de texto).
        definir_cor_vidro(kw["bg"])


def cor_bg_atual() -> str:
    """Cor de fundo atual do tema (usada no blend da capa do painel)."""
    return _PALETA["bg"]


class WaveformArea(tk.Canvas):
    def __init__(self, master, on_seek=None, bg=None, vidro=False, **kw):
        self._vidro = False
        _bg = cor_vidro() if vidro else (bg or _PALETA["bg"])
        super().__init__(master, bg=_bg, highlightthickness=0, **kw)
        if vidro:
            # Fundo vira a cor-chave => pixels de fundo clicáveis-através,
            # revelando a capa única desenhada no canvas do painel atrás.
            self._vidro = tornar_vidrado(self)
        self.on_seek = on_seek
        self._mudo = False
        self._mins = None
        self._maxs = None
        self._dur = 0.0
        self._barras: list[int] = []      # ids dos itens no canvas
        self._glow: list[int] = []        # ids das linhas de halo/glow
        self._idx_colorido = 0             # até qual coluna já está "tocada"
        self._frac_atual = 0.0             # última fração recebida (sobrevive a redraws)
        self._linha_pos = None
        # Capa do MP3 como marca d'água DE DENTRO do canvas (CTk não tem
        # transparência real entre widgets: fg_color="transparent" vira a cor
        # do tema => a capa desenhada atrás das linhas fica escondida. Aqui a
        # capa é um item do PRÓPRIO canvas, logo abaixo das barras: sempre visível.)
        self._capa = None                  # PIL.Image RGB original (sem blend)
        self._capa_banda = None            # (frac_ini, frac_fim) ou None = imagem toda
        self._capa_photo = None            # tk.PhotoImage em cache
        self._capa_cache_key = None        # (w, h, bg, banda) do cache
        self.bind("<Button-1>", self._ao_clique)
        self.bind("<B1-Motion>", self._ao_arrastar)
        self._placeholder()

    # ---------------- API pública ----------------
    def definir_capa(self, img_pil, banda=None):
        """Recebe a capa do MP3 (PIL.Image RGB) como marca d'água de fundo.

        `banda` opcional = (frac_ini, frac_fim): a fração VERTICAL da imagem
        que este canvas deve exibir (0..1). Usado para fatiar UMA única capa
        entre as linhas de stems: cada linha mostra sua faixa e, juntas,
        formam uma imagem só ocupando todo o fundo da área de stems."""
        self._capa = img_pil
        self._capa_banda = banda
        self._capa_photo = None
        self._capa_cache_key = None
        if self._mins is not None:
            self._redesenhar()

    def limpar(self):
        self._mins = self._maxs = None
        self._dur = 0.0
        self._idx_colorido = 0
        self._mudo = False
        self._placeholder()

    def carregar(self, caminho: str):
        """Calcula os picos do arquivo e redesenha. Chamado ao iniciar um áudio."""
        from audio_utils import calcular_picos
        try:
            mins, maxs, dur = calcular_picos(caminho, N_COLUNAS)
        except Exception:
            self.limpar()
            return
        self.carregar_dados(mins, maxs, dur)

    def carregar_dados(self, mins, maxs, dur):
        """Desenha a waveform com picos já calculados (usado por threads)."""
        self._mins = mins
        self._maxs = maxs
        self._dur = dur
        self._idx_colorido = 0
        self._mudo = False
        self.bind("<Configure>", self._on_resize_carregado)
        self._redesenhar()

    def definir_mudo(self, mudo: bool):
        """True = mostra linha reta (stem 'removido' do mix); False = waveform."""
        if mudo == self._mudo:
            return
        self._mudo = mudo
        if self._mins is not None:
            self._redesenhar()

    def redesenhar_se_tem_dados(self):
        """Usado na troca de tema: atualiza o fundo e redesenha."""
        if self._vidro:
            # O fundo do canvas vidro deve casar com a NOVA cor-chave (senão
            # ele deixaria de ficar transparente); re-aplica a key também.
            try:
                self.configure(bg=cor_vidro())
                tornar_vidrado(self)
            except Exception:
                pass
        else:
            try:
                self.configure(bg=_PALETA["bg"])
            except Exception:
                pass
        if self._mins is not None:
            self._redesenhar()

    def resetar_posicao(self):
        """Volta a cor das barras para o estado inicial (playback parado)."""
        self.atualizar_frac(0.0)

    def _on_resize_carregado(self, _event=None):
        if self._mins is not None:
            self._redesenhar()

    def atualizar_frac(self, frac: float):
        """Fração 0..1 única para TODOS os waveforms (linhas alinhadas).
        A fração é SEMPRE memorizada (_frac_atual) e restaurada após redraw."""
        frac = max(0.0, min(1.0, frac))
        self._frac_atual = frac
        if self._mins is None or self.winfo_width() < 10:
            return
        idx = int(frac * len(self._mins))
        if idx != self._idx_colorido:
            inicio, fim = sorted((self._idx_colorido, idx))
            self._pintar_barras(inicio, fim, idx > self._idx_colorido)
            self._idx_colorido = idx
        self._mover_linha_pos()

    def _pintar_barras(self, inicio: int, fim: int, tocado: bool):
        """Pinta o intervalo [inicio, fim) de barras.

        tocado=True  => fill E outline = cor de tocado (azul uniforme);
        tocado=False => fill=barra + outline da paleta (não tocado).

        O outline precisa acompanhar o fill: com barras finas (~1 px), se só
        o fill mudasse, a rasterização de cada barra mostrava ora o fill ora
        o outline => listrado azul/cinza no trecho tocado (bug sessão 27).
        Juntos, o trecho tocado fica de uma cor só."""
        if tocado:
            cor = _PALETA["tocado"]
            for item in self._barras[inicio:fim]:
                self.itemconfigure(item, fill=cor, outline=cor)
        else:
            barra = _PALETA["barra"]
            ol = _PALETA.get("outline") or ""
            for item in self._barras[inicio:fim]:
                self.itemconfigure(item, fill=barra, outline=ol)

    def _mover_linha_pos(self):
        """Move linha de posição + halo mantendo x idêntico em todos os canvases."""
        if self._linha_pos is None:
            return
        w = self.winfo_width()
        x = self._frac_atual * w
        h = self.winfo_height()
        self.coords(self._linha_pos, x, 2, x, h - 2)
        for g in self._glow:
            self.coords(g, x, 2, x, h - 2)

    # ---------------- interno ----------------
    def _aplicar_frac(self):
        """Pinta/posiciona conforme _frac_atual (usado pós-redraw)."""
        if self._mins is None:
            return
        idx = int(self._frac_atual * len(self._mins))
        if idx > self._idx_colorido:
            self._pintar_barras(self._idx_colorido, idx, True)
            self._idx_colorido = idx
        self._mover_linha_pos()

    def _placeholder(self):
        self.delete("all")
        self._barras = []
        self._glow = []
        self._linha_pos = None
        self._idx_colorido = 0
        self.bind("<Configure>", self._on_resize_ph)
        self._draw_placeholder_text()

    def _on_resize_ph(self, _event=None):
        self.delete("placeholder")
        self._draw_placeholder_text()

    def _draw_placeholder_text(self):
        w = max(self.winfo_width(), 200)
        h = max(self.winfo_height(), 40)
        self.create_text(w // 2, h // 2, text="— sem áudio carregado —",
                         fill=_PALETA["placeholder"], tags="placeholder")

    def _ao_clique(self, event):
        self._fazer_seek(event.x)

    def _ao_arrastar(self, event):
        self._fazer_seek(event.x)

    def _fazer_seek(self, x: float):
        if self.on_seek is None or self._dur <= 0:
            return
        frac = max(0.0, min(1.0, x / max(1, self.winfo_width())))
        self.on_seek(frac * self._dur)

    def _desenhar_capa(self, w: int, h: int):
        """Desenha a capa (esticada, mesclada ao fundo do tema) como item do
        FUNDO do canvas — abaixo das barras de waveform.

        Com `banda` definida, exibe apenas a fatia vertical daquela faixa da
        imagem (todas as fatias somadas = UMA capa única ocupando a área)."""
        if self._capa is None:
            return
        from PIL import Image
        bg = _PALETA["bg"]
        key = (w, h, bg, self._capa_banda)
        if self._capa_cache_key != key:
            img = self._capa
            if self._capa_banda is not None:
                f0, f1 = self._capa_banda
                altura = img.height
                y0 = max(0, min(altura - 1, int(f0 * altura)))
                y1 = max(y0 + 1, min(altura, int(f1 * altura)))
                img = img.crop((0, y0, img.width, y1))
            img = img.resize((w, h), Image.LANCZOS)
            fondo = Image.new("RGB", img.size, bg)
            img = Image.blend(fondo, img, CAPA_ALPHA)
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            self._capa_photo = tk.PhotoImage(data=buf.getvalue())
            self._capa_cache_key = key
        self.create_image(0, 0, anchor="nw", image=self._capa_photo)

    def _redesenhar(self):
        self.delete("all")
        self._barras = []
        self._glow = []
        w = max(self.winfo_width(), 10)
        h = max(self.winfo_height(), 10)
        meio = h / 2.0
        self._desenhar_capa(w, h)
        if self._mudo:
            # stem removido do mix: linha reta fina, sem ondulações
            self.create_line(0, meio, w, meio, fill=_PALETA["mudo"], width=2)
            self._idx_colorido = 0
            self._linha_pos = None
            return
        n = len(self._mins)
        bw = w / n
        escala = (h / 2.0 - 4)
        for i in range(n):
            lo = self._mins[i]
            hi = self._maxs[i]
            if hi - lo < 0.004:  # garante uma barra mínima visível
                lo -= 0.002
                hi += 0.002
            y1 = meio - hi * escala
            y2 = meio - lo * escala
            x = i * bw
            # Outline 1px por barra (sessão 26): garante que o padrão de onda
            # "estilo Audacity" continue visível sobre QUALQUER capa de MP3
            # (o contorno contrasta com a capa por design da paleta, nos dois
            # temas). A capa em si NÃO é alterada.
            item = self.create_rectangle(x, y1, x + max(1.0, bw - 0.5), y2,
                                         fill=_PALETA["barra"],
                                         outline=_PALETA.get("outline") or "",
                                         width=1)
            self._barras.append(item)
        # Glow: halo largo escuro por trás da linha nítida (simula brilho)
        for larg, cor in ((9, _PALETA["glow"]),):
            g = self.create_line(0, 2, 0, h - 2, fill=cor, width=larg)
            self._glow.append(g)
        self._linha_pos = self.create_line(0, 2, 0, h - 2,
                                           fill=_PALETA["linha"], width=2)
        # Outline da caixa do waveform: contorno de 1px que separa as ondas
        # da capa de fundo (a capa NÃO é alterada — só emoldura cada caixa).
        # Desenho por último => fica por cima de tudo, inclusive da linha
        # de posição nas bordas (frac 0/1).
        cor_outline = _PALETA.get("outline")
        if cor_outline:
            self.create_rectangle(1.0, 1.0, w - 1.0, h - 1.0,
                                 outline=cor_outline, width=2, tags="outline")
        self._idx_colorido = 0
        self._aplicar_frac()  # restaura posição/cores após redraw