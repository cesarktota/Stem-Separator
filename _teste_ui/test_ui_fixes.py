# -*- coding: utf-8 -*-
"""Verifica os 3 fixes: texto legível no tema claro, % centrado na barra e
stems ocupando a largura total. Roda com janela real, fecha sozinha."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import app as appmod

resultados = []

def check(nome, ok, detalhe=""):
    resultados.append((nome, bool(ok), detalhe))

def varrer(w):
    for c in w.winfo_children():
        yield c
        yield from varrer(c)

def main():
    a = appmod.App()
    a.geometry("1080x720")

    def fase1():
        # --- Fix 1: botões transparentes com text_color dinâmico (tuple) ---
        achou = 0
        for c in varrer(a):
            if c.__class__.__name__ == "CTkButton":
                tc = c.cget("text_color")
                if isinstance(tc, (tuple, list)) and len(tc) == 2:
                    achou += 1
        check("buttons transparentes com text_color tuple", achou >= 3, f"achou={achou}")

        # --- Fix 1b: modo claro -> texto do botão escuro ---
        a._trocar_tema("Claro")
        a.update_idletasks(); a.update()
        btn_conf = None
        for c in varrer(a):
            try:
                if c.__class__.__name__ == "CTkButton" and "Configura" in str(c.cget("text")):
                    btn_conf = c
                    break
            except Exception:
                pass
        if btn_conf is not None:
            try:
                fg = btn_conf._text_label.cget("fg")
                ok = isinstance(fg, str) and fg.lower().startswith("#1a1a1a")
                check("texto 'Configurações' escuro no tema claro", ok, f"fg={fg}")
            except Exception as e:
                check("texto 'Configurações' escuro no tema claro", False, str(e))
        else:
            check("botão Configurações encontrado", False)
        a._trocar_tema("Escuro")

        # --- Fix 2: % desenhado direto no canvas da barra (sem fundo) ---
        check("% via canvas interno", a._pct_id is not None,
              f"_pct_id={a._pct_id}")
        a._set_progresso(0.5)
        a.update_idletasks()
        check("progresso seta 0.5", abs(a.progresso.get() - 0.5) < 1e-6)
        if a._pct_id is not None:
            txt = a.progresso._canvas.itemcget(a._pct_id, "text")
            check("texto % no canvas", txt == "50%", f"text={txt!r}")

        # --- Fix 3: linhas de stem ocupam a largura total ---
        a._limpar_stems()
        for nome in ("vocals", "drums"):
            a._adicionar_stem(nome, "caminho_inexistente.wav")
        a.update_idletasks(); a.update()
        fs_w = a.frame_stems.winfo_width()
        linhas = [w for w in a.frame_stems.winfo_children()
                  if w.__class__.__name__ in ("CTkFrame", "Frame")]
        larguras = [l.winfo_width() for l in linhas]
        check("linhas de stem ~largura total",
              bool(larguras) and max(larguras) > fs_w * 0.85,
              f"frame_stems={fs_w}, linhas={larguras}")

        a.after(200, a.destroy)

    a.after(500, fase1)
    a.mainloop()

    falhas = [r for r in resultados if not r[1]]
    for nome, ok, det in resultados:
        print(("OK  " if ok else "FAIL") + f"  {nome}  {det}")
    print("UI_FIXES_OK" if not falhas else f"UI_FIXES_FALHAS={len(falhas)}")

if __name__ == "__main__":
    main()