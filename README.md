# 🎛️ Stem Separator — Separador de Instrumentos para Windows

Aplicativo desktop em português que separa um arquivo de áudio (MP3, WAV, FLAC, OGG…)
em **stems** (faixas individuais de cada instrumento) usando IA, com **player completo
com visualização de forma de onda estilo Audacity**, mixes rápidos por instrumento e
compatibilidade com **qualquer PC** (sem GPU, GPU AMD ou GPU NVIDIA).

Motor de separação: **[Demucs](https://github.com/facebookresearch/demucs)** (Meta / facebookresearch),
o melhor separador open-source disponível.

## ✨ Funcionalidades

- Separar em **4 stems**: bateria, baixo, vocais e outros — ou **6 stems** (+ guitarra e piano)
- **Funciona em qualquer PC**:
  - Sem placa de vídeo → roda em CPU automaticamente
  - GPU AMD → PyTorch não usa CUDA no Windows, então roda em CPU (mais lento, mas funcional)
  - GPU NVIDIA → aceleração CUDA (muito rápido)
  - Seletor "Dispositivo: Automático / Somente CPU / GPU NVIDIA" no app
- **Player completo** na barra inferior: ▶ tocar / ⏸ pausar / ⏹ parar,
  tempo atual / duração total e **seek clicando na forma de onda**
- **Waveform estilo Audacity em cada stem**: barras min/max por bloco, trecho já
  tocado em azul, linha de posição laranja; clicar em qualquer forma de onda
  (de qualquer stem) navega a reprodução inteira para aquele ponto
- **Mix ao vivo**: marque/desmarque stems com os checkboxes e o som acompanha
  na hora, sem pausar (✅ Selecionar todos / ⬜ Desmarcar todos)
- **Volume individual por stem**: cada linha de instrumento tem seu próprio
  slider de volume (aplica ao vivo); o volume da barra inferior é o GERAL
  (escala tudo proporcionalmente), com % ao lado
- **Player multi-stem**: os stems marcados tocam juntos em tempo real; o waveform
  inferior mostra a soma de todos
- **Tema claro/escuro** (em ⚙️ Configurações)
- **Barra de progresso com % numérico** durante a separação (alimentada pelo
  progresso real do modelo)
- **Executável único** (opcional): `build_exe.bat` gera `dist\StemSeparator.exe`
  (~281 MB, PyTorch **sem CUDA**) que roda em qualquer Windows 10/11 — sem GPU,
  com GPU AMD ou NVIDIA — sem precisar instalar Python
- **Atalho na Área de Trabalho**: criado automaticamente pelo `instalar.bat`
  (ou manualmente com `python atalho.py`), com ícone próprio gerado em `icone.ico`
  (também aplicado à barra de título da janela)
- Escolha da pasta de saída (padrão: `<pasta do app>\stems\<nome da música>\<modelo de IA>` — uma subpasta por modelo evita mistura de stems)
- Os arquivos WAV separados ficam salvos — use-os em qualquer outro programa

## 🚀 Como usar

1. **Primeira vez:** dê dois cliques em `instalar.bat`
   - Cria um ambiente virtual Python e instala todas as dependências
   - Baixa o PyTorch (~2 GB) — só acontece uma vez
   - Cria o atalho "Stem Separator" na Área de Trabalho automaticamente
2. **Depois:** use o atalho na Área de Trabalho ou `executar.bat`
3. No app:
   - Clique em **📂 Abrir música** e escolha seu MP3 — a **separação começa
     sozinha**, acompanhada pela barra de progresso no topo
   - Quando terminar, cada instrumento aparece como uma linha com waveform,
     checkbox (liga/desliga ao vivo) e slider de volume individual
   - Marque/desmarque os stems com os **checkboxes** para montar o mix ao
     vivo; clique em qualquer forma de onda para navegar na reprodução
   - Ajuste pasta de saída, tema (claro/escuro), modelo de IA e dispositivo
     em **⚙️ Configurações**; o fluxo completo está em **❓ Ajuda**

## ⚙️ Requisitos

- Windows 10/11
- Python 3.10 ou mais recente ([python.org](https://www.python.org/downloads/)) —
  marque **"Add Python to PATH"** na instalação

## 📝 Observações

- **GPUs AMD no Windows**: o PyTorch oficial não oferece suporte CUDA/ROCm para AMD
  no Windows; nesses PCs a separação roda em **CPU**. A separação em CPU pode levar
  de alguns segundos a vários minutos por música, conforme o hardware. Os modelos
  oferecidos no app (HTDemucs e HTDemucs 6S) têm os pesos embutidos no executável.
- **Executável único (`StemSeparator.exe`, ~281 MB)**: foi compilado **sem CUDA** de
  propósito para caber em qualquer PC. Características:
  - Usa CPU mesmo em PCs com GPU NVIDIA (mais lento que a versão `.venv` + CUDA).
  - **Os pesos dos modelos HTDemucs e HTDemucs 6S vão embutidos no exe** (pasta
    `pesos/`): nesses dois modelos o app roda **100% offline**, sem criar
    nenhuma pasta ou arquivo de cache no PC de destino.
  - Os modelos **MDX** e **MDX Extra** não estão embutidos (adicionariam ~1,3 GB
    ao exe). Eles ainda funcionam em PCs **com internet** (o Demucs baixa os pesos
    para `%USERPROFILE%\.cache\torch` na 1ª uso), mas falham em PCs sem conexão.
  - Cada abertura descompacta para `%TEMP%` (alguns segundos na 1ª vez).
  - Para gerar outro: `build_exe.bat` (reproduz o build a partir da pasta `pesos/`).
- Formatos testados e funcionando: **MP3, WAV, FLAC, OGG** (decodificação nativa,
  sem precisar de nada instalado). M4A/AAC/WMA só funcionam se houver FFmpeg no sistema.
- **Backing vocal × vocal principal**: os modelos do Demucs separam por categoria
  (vocals, drums, bass, other/guitar/piano) — nenhum isola backing vocal do vocal
  principal. Isso exigiria modelos especializados de terceiros (ex.: UVR/BS-RoFormer),
  não disponíveis no pacote Demucs. O modelo **htdemucs_6s** é a opção mais completa.
- Todos os stems e mixes ficam em WAV na pasta de saída.

## ⚠️ Aviso antivírus (falsos positivos)

Executáveis compilados com PyInstaller (especialmente comprimidos com UPX) podem ser
apontados como ameaça por alguns antivírus — é um **falso positivo conhecido e comum**
esse tipo de build, não um problema com o app. O código-fonte está 100% disponível
neste repositório para auditoria, e o `build_exe.bat` permite gerar o executável
você mesmo a partir do código. Se o seu antivírus bloquear o `StemSeparator.exe`,
o suspeito é o empacotamento — você pode excluí-lo nas configurações do antivírus
ou compilar o exe por conta própria.

## 🗂️ Estrutura do código

| Arquivo | Responsabilidade |
|---|---|
| `app.py` | Interface (CustomTkinter) e orquestração |
| `player.py` | Reprodução pygame com seek/pause/posição (relógio próprio) |
| `audio_utils.py` | Leitura de WAV, picos do waveform, geração de mixes (numpy) |
| `waveform_canvas.py` | Canvas da forma de onda (estilo Audacity) |
| `atalho.py` | Criação do atalho .lnk na Área de Trabalho + ícone |
| `teste_e2e.py` | Teste ponta-a-ponta (gera MP3 sintético e separa) |
| `smoke_app.py` | Smoke test da GUI (abre e fecha) |
| `build_exe.bat` | Gera o executável único `dist\StemSeparator.exe` (CPU-only) |
| `.venv_cpu/` | Ambiente de build do executável (não usar para rodar o app) |

## 🧩 Créditos

- [Demucs](https://github.com/facebookresearch/demucs) — separação de música (MIT)
- [customtkinter](https://github.com/TomSchimansky/CustomTkinter) — interface moderna (MIT)
- [pygame](https://github.com/pygame/pygame) — reprodução de áudio (LGPL)
- [PyTorch](https://pytorch.org) — motor de IA (BSD)

💡 Este projeto foi desenvolvido no [LM Studio Bionic](https://lmstudio.ai) com o modelo **Qwen4 35B A3B**.

## ⚠️ Aviso sobre direitos autorais

Este software separa os instrumentos de arquivos de áudio que **você fornecer**.
A licença MIT cobre o código; ela não outorga direitos sobre as músicas processadas.
Separar e redistribuir faixas protegidas por direitos autorais pode ser ilegal na sua
jurisdição — use apenas conteúdo que você tem o direito de usar (suas próprias gravações,
conteúdo com licença livre, ou uso pessoal onde a lei permitir).

## 📄 Licença

[Código sob MIT License](LICENSE). Os modelos de IA do Demucs
são distribuídos pela Meta sob a licença MIT do projeto Demucs.
