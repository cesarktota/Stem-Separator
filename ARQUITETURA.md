# Arquitetura — Stem Separator

Mapa rápido para desenvolvimento (e para agentes de IA retomarem contexto).
Versão desta página: sessão 31.

## Visão geral

App desktop Windows de separação de instrumentos (stems) + player multicanal
com waveform estilo Audacity. Exe único (PyInstaller), roda offline, sem GPU
obrigatória (CPU/AMD funcionam; NVIDIA CUDA acelera se houver).

```
arquivo de entrada (mp3/wav/flac/ogg)
        │  (dialog OU drag&drop Win32 => botão "Enviar")
        ▼  subprocess filho (--separar-bg) => Demucs separa
   stems WAV (bass/drums/other/vocals [+guitar/piano])
        │
        ▼  player.py  ── um canal SDL por stem ──► saída de áudio
        │            ▲
        │            │  volume por stem, mute ao vivo, seek, velocidade/pitch
        ▼
   app.py (UI CustomTkinter) ── waveform_canvas.py (canvas Audacity-style)
```

## Módulos

| Arquivo | Papel | Pontos-chave |
|---|---|---|
| `app.py` | UI completa (CustomTkinter) | `_adicionar_stem` (linha por stem), `_tick_player` (loop 50 ms), `_trocar_tema` (claro/escuro + fix CTk), `_abrir_equalizador` (5 bandas VERTICAIS tk.Scale + velocidade + pitch), `_abrir_metronomo` (SEMPRE sincronizado com o BPM da música, sem controle de BPM), `_enviar_ou_cancelar` (botão Enviar/Cancelar), `_carregar_arquivo_externo` (fluxo único dialog/drag&drop), DnD Win32 (`_dnd_proc`/`_subclassar_hwnd`) |
| `player.py` | Áudio (pygame/SDL) | canais por stem (sync por loop fechado), `curva_eq_em_w` (5 peaking RBJ, numpy puro), `_wsola` (time-stretch sem pitch), `_resample_lin` (pitch), worker assíncrono → `_eq_pronto` → aplicado no `_tick_player`; `_versao_sync` incrementa a cada mudança de vel/pitch (metrônomo re-ancora via esse contador) |
| `waveform_canvas.py` | Canvas da onda | picos min/max por coluna, linha de posição laranja, glow, outline, capa do MP3 como fundo vidrado, `define_paleta`, `tornar_vidrado`, `cor_vidro`/`cor_bg_atual` |
| `audio_utils.py` | I/O de áudio | `ler_wav_mono`, `calcular_picos`, `picos_do_mix`, `estimar_bpm`, `extrair_capa_mp3`, `classificar_stem` |
| `atalho.py` | atalho de área de trabalho (não usado no build final) | |
| `_teste_ui/` | testes de regressão | `SDL_AUDIODRIVER=dummy`; rodar com `.venv/Scripts/python.exe -X utf8` |
| `build_exe.bat` + `StemSeparator.spec` | build do exe único | usa `.venv_cpu` (torch CPU); UPX opcional |

## Fluxos assíncronos (nunca travam a UI)

- **Separação**: PROCESSO FILHO (`--separar-bg entrada saida modelo disp`) =>
  permite CANCELAR no meio (proc.terminate()).stdout do filho vira a barra de
  progresso via `_ler_progresso_filho` (incremental UTF-8 → `_QueueWriter` → `_log`).
- **EQ / velocidade / pitch**: `Player` guarda alvo; worker regenera buffers →
  `_tick_player` aplica e relança canais JUNTOS (`_versao_sync`).
- **Picos de waveform**: thread → `wave.carregar_dados` via `after`.

## Decisões que parecem "bug" mas são proposital

- Canais SDL separados (não soma num buffer único): volume/mute ao vivo sem
  pausas (documentado no topo de `player.py`).
- `CTkSlider.set()` NÃO dispara `command` → o app chama os callbacks à mão.
- Linhas de stem são `tk.Frame` puro com color-key transparency (`tornar_vidrado`)
  para a capa do MP3 aparecer atrás de tudo. Duas janelas layered ENCADEADAS
  quebram cliques dos filhos (bug v1.1) — por isso a linha NÃO é vidrada.
- Capa do MP3 = UMA imagem única desenhada no canvas do painel rolável.
- Drag&drop usa Win32 puro (subclass de WNDPROC via SetWindowLongPtrW +
  DragAcceptFiles por widget) — sem tkinterdnd2, para não inchar o exe.
- Botão "Enviar" é OBRIGATÓRIO antes da separação (pedido do usuário,
  sessão 31): abrir arquivo/drag&drop só carrega; nada roda até clicar.
- Metrônomo NÃO tem mais controle de BPM: segue SEMPRE o BPM da música
  (× velocidade do EQ). Combobox de compasso continua.

## Convenções

- PT-BR em UI e comentários.
- `planejamento.txt` = guia vivo de sessões, de USO INTERNO (gitignored).
- Exe único, pequeno, sem downloads no PC do usuário.
- Nome do usuário/crédito correto: **César Quaglio** (nunca "Cesar Squaglio").
- Release no GitHub: tag vX.Y + exe como asset (host uploads.github.com).
  Token fine-grained só via env GH_TOKEN, nunca em arquivo.