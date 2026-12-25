# -*- coding: utf-8 -*-
"""Verifica: barra em 100% mostra o nome do arquivo; em 50% mostra '50%'."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import app as appmod

a = appmod.App()
a.withdraw()
a.arquivo_entrada.set("C:/tmp/L'Arc-en-Ciel Bluray Eyes.mp3")
a._set_progresso(0.5)
txt50 = a.progresso._canvas.itemcget(a._pct_id, "text")
a._set_progresso(1.0)
txt100 = a.progresso._canvas.itemcget(a._pct_id, "text")
ok = (txt50 == "50%") and (txt100 == "L'Arc-en-Ciel Bluray Eyes.mp3")
print("50%:", repr(txt50), "| 100%:", repr(txt100))
a.destroy()
print("NOME_BARRA_OK" if ok else "FALHA")
