# -*- coding: utf-8 -*-
"""Smoke test: abre a GUI, espera 3s e fecha. Valida importação e montagem da UI."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import audio_utils  # noqa: F401
from player import Player  # noqa: F401
from waveform_canvas import WaveformArea  # noqa: F401
import app as appmod


def main():
    a = appmod.App()
    a.after(3000, a.destroy)
    a.mainloop()
    print("SMOKE_OK")


if __name__ == "__main__":
    main()