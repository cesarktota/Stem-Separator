# Arquitetura — Stem Separator

Mapa rápido para desenvolvimento (e para agentes de IA retomarem contexto).
Versão desta página: sessão 25.

## Visão geral

App desktop Windows de separação de instrumentos (stems) + player multicanal
com waveform estilo Audacity. Exe único (PyInstaller), roda offline, sem GPU
obrigatória (CPU/AMD funcionam; NVIDIA CUDA acelera se houver).

```
arquivo de entrada (mp3/wav/flac/ogg)
        │
        ▼  audio_utils.py  (decodificação via demucs/torchaudio ou ffmpy)
   separação Demucs (htdemucs / htdemucs_6s)
        │
        ▼  stems WAV (bass/drums/other/vocals [+guitar/piano])
   player.py  ── um canal SDL por stem ──►  saída de áudio (mix ao vivo)
        │            ▲
        │            │  volume por stem, mute ao vivo, seek, velocidade/pitch
        ▼
   app.py (UI CustomTkinter) ── waveform_canvas.py (canvas Audacity-style)
```

## Módulos

| Arquivo | Papel | Pontos-chave |
|---|---|---|
| `app.py` | UI completa (CustomTkinter) | `_adicionar_stem` (linha por stem), `_tick_player` (loop 50 ms: posição, LEDs, resultado async do EQ/velocidade), `_trocar_tema` (claro/escuro + fix CTk), `_abrir_equalizador` (5 bandas + velocidade + pitch), `_abrir_metrologo`, barra inferior (play/volume) |
| `player.py` | Áudio (pygame/SDL) | canais por stem (sync por loop fechado), `curva_eq_em_w` (5 peaking RBJ, numpy puro), `_wsola` (time-stretch sem pitch), `_resample_lin` (pitch), worker assíncrono `_worker_proc` (EQ+vel+pitch) → `_eq_pronto` → aplicado no `_tick_player` |
| `waveform_canvas.py` | Canvas da onda | picos min/max por coluna, linha de posição laranja, glow, outline 2 px, capa do MP3 como fundo vidrado, `define_paleta` |
| `audio_utils.py` | I/O de áudio | `ler_wav_mono`, `calcular_picos`, `picos_do_mix`, `estimar_bpm`, `extrair_capa_mp3`, `classificar_stem`, `nome_stem_pt` |
| `atalho.py` | atalho de área de trabalho (opcional, não usado no build final) | |
| `_teste_ui/` | testes de regressão headless | `SDL_AUDIODRIVER=dummy`; rodar com `.venv/Scripts/python.exe -X utf8` |
| `build_exe.bat` | build do exe único | usa `.venv_cpu` (torch CPU); UPX opcional |

## Fluxos assíncronos (nunca travam a UI)

- **Separação**: thread daemon → `_log` captura % → barra de progresso.
- **EQ / velocidade / pitch**: `Player` guarda alvo; worker regenera buffers
  (FFT do EQ + resample + WSOLA) → `_eq_pronto` → `_tick_player` aplica via
  `aplicar_resultado_eq` e relança canais JUNTOS (`_versao_sync`).
- **Picos de waveform**: thread → `wave.carregar_dados` via `after`.

## Decisões que parecem "bug" mas são proposital

- Canais SDL separados (não soma num buffer único): volume/mute ao vivo sem
  pausas (histórico da sessão 15f, documentado no topo de `player.py`).
- `CTkSlider.set()` NÃO dispara `command` → o app chama os callbacks à mão.
- Linhas de stem são `tk.Frame` puro com color-key transparency (`tornar_vidrado`)
  para a capa do MP3 aparecer atrás de tudo.
- Capa do MP3 = UMA imagem única desenhada no canvas do painel rolável.

## Convenções

- PT-BR em UI e comentários.
- `planejamento.txt` = guia vivo de sessões, de USO INTERNO (fica só na
  máquina de trabalho; ignorado pelo git, não vai para o GitHub).
- Exe único, pequeno, sem downloads no PC do usuário: nenhuma dependência
  nova além de numpy/pyaudio-equivalente já embutidos.