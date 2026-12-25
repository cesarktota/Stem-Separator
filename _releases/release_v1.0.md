# 🎉 v1.0 — primeira versão estável!

O **Stem Separator** chegou à versão 1.0: um aplicativo completo em português para separar instrumentos de qualquer música, feito para rodar em **qualquer PC Windows** — sem placa de vídeo, sem instalar Python, sem internet.

## ✨ O que este app faz

- **Separação automática**: abra um MP3/WAV/FLAC/OGG e a IA separa os instrumentos sozinha, com barra de progresso (e % numérico)
- **4 ou 6 stems** (bateria, baixo, voz, outros — e guitarra + piano com o modelo HTDemucs 6S)
- **Player estilo Audacity**: forma de onda em cada stem, clique em qualquer ponto para navegar, barra laranja de posição sincronizada em todas as faixas
- **Mix ao vivo**: marque/desmarque instrumentos com checkboxes sem pausar a música; volume individual por faixa, aplicado em tempo real
- **Detecção de BPM** direto do áudio
- **Tema claro/escuro**, interface 100% em português

## 💻 Rode em qualquer PC

- O executável é **único** (~281 MB) e roda em Windows 10/11 sem GPU, com GPU AMD ou NVIDIA
- Os pesos dos modelos HTDemucs já vão **embutidos** — funciona 100% offline, sem criar arquivos de cache no PC de destino

## 🙏 Créditos

Feito com auxílio de IA — orquestrado no [LM Studio Bionic](https://lmstudio.ai) com o modelo **Qwen4 35B A3B**.
Separação de áudio por [Demucs](https://github.com/facebookresearch/demucs) (Meta, MIT). Interface com [customtkinter](https://github.com/TomSchimansky/CustomTkinter) e áudio com [pygame](https://www.pygame.org).

**⬇️ Download:** baixe `StemSeparator.exe` abaixo e execute. Não precisa instalar mais nada.