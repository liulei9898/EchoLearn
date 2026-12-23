# EchoLearn

**Conversación por voz totalmente offline: reconocimiento de voz → LLM local → síntesis de voz. Sin nube y sin API key.**

[简体中文](README.zh-CN.md) · [繁體中文](README.zh-TW.md) · [English](README.md) · [日本語](README.ja.md) · [한국어](README.ko.md) · **Español** · [Français](README.fr.md) · [Deutsch](README.de.md)

![Cliente de escritorio EchoLearn](docs/images/es/client-light.png)

EchoLearn es un asistente de voz de escritorio que funciona en un solo PC con Windows: **cliente PyQt5**, **interfaz de servidor en tkinter** y **servicio HTTP con FastAPI**, además de **TCP / UDP** para motores como Unity. El reconocimiento, el diálogo y la síntesis se ejecutan en local: el audio nunca sale del equipo.

---

## Características

- **Pipeline 100 % offline**: faster-whisper (STT) → modelo GGUF con llama.cpp → síntesis zero-shot con CosyVoice2, con Piper como alternativa ligera.
- **Tres protocolos, un motor**: HTTP `8000`, TCP `8001`, UDP `8002`, con el mismo flujo y las mismas tramas.
- **Streaming por frases**: `transcript → reply → (sentence + audio)* → end`, subtítulos y audio a la vez.
- **Exportación de TTS**: `POST /api/v1/tts?binary=1` devuelve un WAV sin pasar por el LLM.
- **6 voces zero-shot**: añade un clip de 5–20 s en `assets/voices/voices.yaml` para crear una voz nueva.
- **Temas claro / oscuro** en servidor y cliente, interfaz en **8 idiomas** (zh-CN, zh-TW, en, ja, ko, es, fr, de).
- **Gestor de modelos**: catálogo GGUF recomendado, descargas con reanudación (espejo primero) y cambio con un clic.
- **Cambio de modelos desde el cliente**: elige el modelo de diálogo y el de voz (CosyVoice2 / Piper) en la barra del cliente y compáralos sin tocar el servidor.
- **Extras del servidor**: autoprueba de texto y voz, registro en vivo, minimizar a la bandeja, inicio automático del servicio y memoria de la última configuración.
- **Listo para Unity**: clientes de referencia en C# dentro de [`unity/`](unity).

## Cómo funciona

```mermaid
flowchart LR
    A["Micrófono / WAV<br/>16 kHz mono PCM16"] --> B["HTTP / TCP / UDP"]
    B --> C["faster-whisper<br/>reconocimiento"]
    C --> D["LLM GGUF<br/>Qwen3-4B-Instruct · llama.cpp"]
    D --> E["TTS CosyVoice2<br/>alternativa Piper"]
    E --> F["Reproductor del cliente<br/>24 kHz PCM16 / WAV"]
```

## Requisitos

| Elemento | Recomendación |
|---|---|
| SO | Windows 10/11 (principal). El servidor HTTP/TCP/UDP también funciona en Linux/macOS |
| Python | 3.11 |
| GPU | NVIDIA, 8 GB de VRAM recomendados (con 4 GB usa un modelo pequeño; solo CPU es posible pero lento) |
| Disco | ~10 GB para todos los modelos |
| Micrófono | Necesario para «mantener para hablar» (opcional) |

## Instalación

```bash
git clone https://github.com/liulei9898/EchoLearn.git
cd EchoLearn

# 1) Entorno Python 3.11 (conda o venv)
conda create -n echolearn python=3.11 -y
conda activate echolearn

# 2) Dependencias base
pip install -r requirements.txt

# 3) llama.cpp con CUDA (wheel precompilado, mucho más rápido que compilar)
#    https://github.com/abetlen/llama-cpp-python/releases
pip install llama_cpp_python-0.3.37-py3-none-win_amd64.whl
```

### Código y dependencias de CosyVoice2 (voz natural)

```bash
git clone https://github.com/FunAudioLLM/CosyVoice.git third_party/CosyVoice-main
cd third_party/CosyVoice-main
git submodule update --init --recursive      # descarga Matcha-TTS
cd ../..
scripts\install_cosyvoice_deps.bat           # torch CUDA + dependencias de ejecución
```

> Si solo quieres la voz ligera de Piper, omite este paso y usa `config.8gb-lite.yaml`.

### Descarga de modelos

| Uso | Modelo | HuggingFace | Tamaño |
|---|---|---|---|
| LLM (por defecto) | Qwen3-4B-Instruct-2507 · Q4_K_M | [unsloth/Qwen3-4B-Instruct-2507-GGUF](https://huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF) | 2.33 GB |
| LLM (mínimo) | Qwen2.5-0.5B-Instruct · Q4_K_M | [bartowski/Qwen2.5-0.5B-Instruct-GGUF](https://huggingface.co/bartowski/Qwen2.5-0.5B-Instruct-GGUF) | 0.37 GB |
| LLM | Qwen2.5-1.5B-Instruct · Q4_K_M | [bartowski/Qwen2.5-1.5B-Instruct-GGUF](https://huggingface.co/bartowski/Qwen2.5-1.5B-Instruct-GGUF) | 0.92 GB |
| LLM | Qwen2.5-3B-Instruct · Q4_K_M | [bartowski/Qwen2.5-3B-Instruct-GGUF](https://huggingface.co/bartowski/Qwen2.5-3B-Instruct-GGUF) | 1.80 GB |
| LLM | Qwen2.5-7B-Instruct · Q4_K_M | [bartowski/Qwen2.5-7B-Instruct-GGUF](https://huggingface.co/bartowski/Qwen2.5-7B-Instruct-GGUF) | 4.36 GB |
| LLM | Qwen2.5-14B-Instruct · Q4_K_M | [bartowski/Qwen2.5-14B-Instruct-GGUF](https://huggingface.co/bartowski/Qwen2.5-14B-Instruct-GGUF) | 8.37 GB |
| LLM | Phi-3.5-mini-instruct · Q4_K_M | [bartowski/Phi-3.5-mini-instruct-GGUF](https://huggingface.co/bartowski/Phi-3.5-mini-instruct-GGUF) | 2.23 GB |
| LLM | Llama-3.2-3B-Instruct · Q4_K_M | [bartowski/Llama-3.2-3B-Instruct-GGUF](https://huggingface.co/bartowski/Llama-3.2-3B-Instruct-GGUF) | 1.88 GB |
| STT | faster-whisper large-v3-turbo (CT2) | [deepdml/faster-whisper-large-v3-turbo-ct2](https://huggingface.co/deepdml/faster-whisper-large-v3-turbo-ct2) | ~1.6 GB |
| TTS (natural) | CosyVoice2-0.5B | [FunAudioLLM/CosyVoice2-0.5B](https://huggingface.co/FunAudioLLM/CosyVoice2-0.5B) · [ModelScope iic/CosyVoice2-0.5B](https://modelscope.cn/models/iic/CosyVoice2-0.5B) | ~2 GB |
| TTS (ligero) | Piper `zh_CN-huayan-medium` | [rhasspy/piper-voices](https://huggingface.co/rhasspy/piper-voices/tree/main/zh/zh_CN/huayan/medium) | 63 MB |

Dos formas de descargarlos:

```bash
# A) un solo comando (espejo hf-mirror primero, CosyVoice vía ModelScope)
python scripts/download_models.py             # todos
python scripts/download_models.py --only llm  # solo el LLM por defecto

# B) manual, en estas rutas
#    models/Qwen3-4B-Instruct-2507-Q4_K_M.gguf
#    models/whisper/faster-whisper-large-v3-turbo/
#    models/CosyVoice2-0.5B/
#    models/piper/zh_CN-huayan-medium.onnx (+ .onnx.json)
```

Los modelos **no** se incluyen en el repositorio (ver `.gitignore`).

## Ejecución

```bash
# servidor: HTTP + TCP + UDP (config por defecto: config.8gb.yaml)
python -m server.main --config config.8gb.yaml --protocol http,tcp,udp

# en Windows también puedes usar run_server.bat / run_client.bat
python client/client_qt.py
```

La interfaz del servidor arranca el servicio automáticamente (`EchoLearnServer.exe --no-autostart` lo desactiva). La primera vez tarda 10–60 s en cargar los modelos en VRAM.

| Configuración | STT | TTS | VRAM | Uso |
|---|---|---|---|---|
| `config.yaml` | large-v3-turbo | CosyVoice2 (fp32) | 12 GB+ | máxima calidad |
| `config.8gb.yaml` | large-v3-turbo | CosyVoice2 (fp16) | 8 GB | por defecto |
| `config.8gb-lite.yaml` | large-v3-turbo | Piper | 6 GB | arranque más rápido, sin CosyVoice |

### Cambiar el modelo de diálogo

- **GUI**: ventana del servidor → «Modelo» → «Gestionar» → descargar → «Usar este modelo» → reiniciar el servicio.
- **CLI**: `--model qwen2.5-3b-instruct-q4km` (id de [`assets/models.yaml`](assets/models.yaml)) o `--model-path D:/models/xxx.gguf`.
- La elección se guarda en `settings.json` (`llm_model_id` / `llm_model_path`) y sobrescribe `llm.model_path`.

## API en un minuto

Referencia completa (curl / Python / C# / JavaScript): [`docs/API.md`](docs/API.md).

```bash
# estado
curl http://127.0.0.1:8000/health

# chat de texto (JSON + WAV en base64)
curl -X POST http://127.0.0.1:8000/api/v1/chat/text \
     -H "Content-Type: application/json" \
     -d '{"session_id":"demo","text":"Hola, preséntate","voice":"female_young"}'

# exportar solo TTS → tts.wav
curl -X POST "http://127.0.0.1:8000/api/v1/tts?binary=1" \
     -H "Content-Type: application/json" \
     -d '{"text":"Hola, ¿qué tal?","voice":"male_calm"}' -o tts.wav

# chat de voz con tramas en streaming
curl -N -X POST "http://127.0.0.1:8000/api/v1/chat?session_id=demo&stream=1" \
     --data-binary "@question.wav" -o frames.bin
```

Trama en streaming (HTTP `?stream=1`, TCP y UDP): `[longitud meta 4 bytes BE][meta JSON UTF-8][payload]`.

## Capturas

| Cliente · claro | Cliente · oscuro |
|---|---|
| ![client light](docs/images/es/client-light.png) | ![client dark](docs/images/es/client-dark.png) |

| Servidor · claro | Servidor · oscuro |
|---|---|
| ![server light](docs/images/es/server-light.png) | ![server dark](docs/images/es/server-dark.png) |

| Gestor de modelos | Estudio TTS |
|---|---|
| ![model manager](docs/images/es/server-models.png) | ![tts](docs/images/es/tts-light.png) |

## Compilar ejecutables

```bat
scripts\build_server_exe.bat   :: dist_server\EchoLearnServer\EchoLearnServer.exe (carpeta)
scripts\build_client_exe.bat   :: dist\EchoLearnClient.exe (archivo único)
```

Coloca la carpeta `models` junto a `EchoLearnServer.exe`; los `config*.yaml` y `assets/` se copian solos.

## Estructura del proyecto

```
EchoLearn/
├─ server/            # pipeline (STT→LLM→TTS), HTTP/TCP/UDP, GUI tkinter, catálogo de modelos
├─ client/            # cliente PyQt5 + transportes + diálogo de ayuda
├─ shared/            # i18n (8 idiomas), temas, ajustes locales
├─ assets/            # cadenas, voces de referencia, catálogo, iconos
├─ docs/API.md        # referencia HTTP / TCP / UDP con ejemplos
├─ unity/             # clientes C# de referencia (HTTP / TCP)
├─ scripts/           # download_models.py, selftest.py, empaquetado PyInstaller
├─ config*.yaml       # presets del servidor (calidad / 8 GB / ligero)
└─ requirements.txt
```

## Créditos

- [Qwen3](https://huggingface.co/Qwen) y [Qwen2.5](https://huggingface.co/Qwen), GGUF de [unsloth](https://huggingface.co/unsloth) y [bartowski](https://huggingface.co/bartowski)
- [faster-whisper](https://github.com/SYSTRAN/faster-whisper) y [CTranslate2](https://github.com/OpenNMT/CTranslate2)
- [CosyVoice](https://github.com/FunAudioLLM/CosyVoice) (FunAudioLLM) y [Matcha-TTS](https://github.com/shivammehta25/Matcha-TTS)
- [Piper](https://github.com/rhasspy/piper) y [rhasspy/piper-voices](https://huggingface.co/rhasspy/piper-voices)
- [llama-cpp-python](https://github.com/abetlen/llama-cpp-python), [PyQt5](https://pypi.org/project/PyQt5/), [sv-ttk](https://github.com/rdbende/Sun-Valley-ttk-theme)

## Licencia

[MIT](LICENSE)