# EchoLearn · 回声学堂

**Offline voice chat, fully local — speech recognition → on-device LLM → speech synthesis. No cloud, no API key.**

[简体中文](README.zh-CN.md) · [繁體中文](README.zh-TW.md) · **English** · [日本語](README.ja.md) · [한국어](README.ko.md) · [Español](README.es.md) · [Français](README.fr.md) · [Deutsch](README.de.md)

![EchoLearn desktop client](docs/images/en/client-light.png)

EchoLearn is a desktop voice assistant you can run on a single Windows machine. It ships with a **PyQt5 client**, a **tkinter server GUI**, a **FastAPI HTTP service**, plus **TCP and UDP** transports for engines such as Unity. Every component — speech recognition, the language model and the voice — runs locally, so the audio never leaves the machine.

---

## Highlights

- **100% offline pipeline** — faster-whisper (STT) → GGUF LLM via llama.cpp → CosyVoice2 zero-shot TTS, with Piper as a lightweight fallback.
- **Three protocols, one engine** — HTTP `8000`, TCP `8001`, UDP `8002`, identical flow and identical streaming frames.
- **Streaming by sentence** — `transcript → reply → (sentence + audio)* → end`, so captions and audio appear while the answer is still being generated.
- **Text-to-speech export** — `POST /api/v1/tts?binary=1` returns a WAV file without touching the LLM.
- **6 zero-shot voices** — drop a 5–20 s reference clip into `assets/voices/voices.yaml` to add your own.
- **Light / dark themes** on both server and client, **8 UI languages** (zh-CN, zh-TW, en, ja, ko, es, fr, de).
- **Model manager** — recommended GGUF models with resume-capable downloads (HuggingFace mirror first), one-click switching.
- **Model switch from the client** — pick the chat model (GGUF) and the speech model (CosyVoice2 / Piper) in the client toolbar and A/B test them without touching the server.
- **Server extras** — built-in text/voice self-test, live log, tray minimization, auto-start, remembered settings.
- **Unity ready** — reference C# clients in [`unity/`](unity).

## How it works

```mermaid
flowchart LR
    A["Microphone / WAV<br/>16 kHz mono PCM16"] --> B["HTTP / TCP / UDP"]
    B --> C["faster-whisper<br/>speech recognition"]
    C --> D["GGUF LLM<br/>Qwen3-4B-Instruct via llama.cpp"]
    D --> E["CosyVoice2 TTS<br/>Piper fallback"]
    E --> F["Client player<br/>24 kHz PCM16 / WAV"]
```

## Requirements

| Item | Recommendation |
|---|---|
| OS | Windows 10/11 (primary). Linux/macOS work for the HTTP/TCP/UDP server side |
| Python | 3.11 |
| GPU | NVIDIA, 8 GB VRAM recommended (4 GB works with a smaller model; CPU-only is possible but slow) |
| Disk | ~10 GB for all models |
| Microphone | Any input device for the hold-to-talk client (optional) |

## Installation

```bash
git clone https://github.com/liulei9898/EchoLearn.git
cd EchoLearn

# 1) Python environment (conda or venv), Python 3.11
conda create -n echolearn python=3.11 -y
conda activate echolearn

# 2) Base dependencies
pip install -r requirements.txt

# 3) llama.cpp with CUDA (prebuilt wheel — much faster than compiling)
#    https://github.com/abetlen/llama-cpp-python/releases
pip install llama_cpp_python-0.3.37-py3-none-win_amd64.whl
```

### CosyVoice2 source and dependencies (natural voice)

```bash
git clone https://github.com/FunAudioLLM/CosyVoice.git third_party/CosyVoice-main
cd third_party/CosyVoice-main
git submodule update --init --recursive      # pulls Matcha-TTS
cd ../..
scripts\install_cosyvoice_deps.bat           # torch CUDA build + runtime deps
```

> Skip this step if you only want the lightweight Piper voice — use `config.8gb-lite.yaml`.

### Download the models

| Role | Model | HuggingFace | Size |
|---|---|---|---|
| LLM (default) | Qwen3-4B-Instruct-2507 · Q4_K_M | [unsloth/Qwen3-4B-Instruct-2507-GGUF](https://huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF) | 2.33 GB |
| LLM (small) | Qwen2.5-0.5B-Instruct · Q4_K_M | [bartowski/Qwen2.5-0.5B-Instruct-GGUF](https://huggingface.co/bartowski/Qwen2.5-0.5B-Instruct-GGUF) | 0.37 GB |
| LLM | Qwen2.5-1.5B-Instruct · Q4_K_M | [bartowski/Qwen2.5-1.5B-Instruct-GGUF](https://huggingface.co/bartowski/Qwen2.5-1.5B-Instruct-GGUF) | 0.92 GB |
| LLM | Qwen2.5-3B-Instruct · Q4_K_M | [bartowski/Qwen2.5-3B-Instruct-GGUF](https://huggingface.co/bartowski/Qwen2.5-3B-Instruct-GGUF) | 1.80 GB |
| LLM | Qwen2.5-7B-Instruct · Q4_K_M | [bartowski/Qwen2.5-7B-Instruct-GGUF](https://huggingface.co/bartowski/Qwen2.5-7B-Instruct-GGUF) | 4.36 GB |
| LLM | Qwen2.5-14B-Instruct · Q4_K_M | [bartowski/Qwen2.5-14B-Instruct-GGUF](https://huggingface.co/bartowski/Qwen2.5-14B-Instruct-GGUF) | 8.37 GB |
| LLM | Phi-3.5-mini-instruct · Q4_K_M | [bartowski/Phi-3.5-mini-instruct-GGUF](https://huggingface.co/bartowski/Phi-3.5-mini-instruct-GGUF) | 2.23 GB |
| LLM | Llama-3.2-3B-Instruct · Q4_K_M | [bartowski/Llama-3.2-3B-Instruct-GGUF](https://huggingface.co/bartowski/Llama-3.2-3B-Instruct-GGUF) | 1.88 GB |
| STT | faster-whisper large-v3-turbo (CTranslate2) | [deepdml/faster-whisper-large-v3-turbo-ct2](https://huggingface.co/deepdml/faster-whisper-large-v3-turbo-ct2) | ~1.6 GB |
| TTS (natural) | CosyVoice2-0.5B | [FunAudioLLM/CosyVoice2-0.5B](https://huggingface.co/FunAudioLLM/CosyVoice2-0.5B) · [ModelScope iic/CosyVoice2-0.5B](https://modelscope.cn/models/iic/CosyVoice2-0.5B) | ~2 GB |
| TTS (light) | Piper `zh_CN-huayan-medium` | [rhasspy/piper-voices](https://huggingface.co/rhasspy/piper-voices/tree/main/zh/zh_CN/huayan/medium) | 63 MB |

Two ways to fetch them:

```bash
# A) one command (HuggingFace mirror first, CosyVoice via ModelScope)
python scripts/download_models.py             # all four
python scripts/download_models.py --only llm  # only the default LLM

# B) manual — place files here
#    models/Qwen3-4B-Instruct-2507-Q4_K_M.gguf
#    models/whisper/faster-whisper-large-v3-turbo/
#    models/CosyVoice2-0.5B/
#    models/piper/zh_CN-huayan-medium.onnx (+ .onnx.json)
```

Model files are **not** committed to this repository (see `.gitignore`).

## Running

```bash
# server: HTTP + TCP + UDP (default config is config.8gb.yaml)
python -m server.main --config config.8gb.yaml --protocol http,tcp,udp

# or double-click run_server.bat / run_client.bat on Windows
python client/client_qt.py
```

The server GUI opens and starts the service automatically (`EchoLearnServer.exe --no-autostart` disables this). On first launch the models are loaded into VRAM — expect 10–60 s.

| Config file | STT | TTS | VRAM | Use case |
|---|---|---|---|---|
| `config.yaml` | large-v3-turbo | CosyVoice2 (fp32) | 12 GB+ | best quality |
| `config.8gb.yaml` | large-v3-turbo | CosyVoice2 (fp16) | 8 GB | default |
| `config.8gb-lite.yaml` | large-v3-turbo | Piper | 6 GB | fastest start, no CosyVoice |

### Protecting the model file (encrypted `.elmm`)

When you hand the app to someone else, you can ship an encrypted model instead of a plain GGUF:

```bash
# 1) client machine: read its machine id and send it to you
python scripts/encrypt_model.py --show-machine

# 2) publisher: encrypt and bind the license to that machine (optional --expires 2027-12-31)
python scripts/encrypt_model.py -i models/Qwen3-4B-Instruct-2507-Q4_K_M.gguf --bind <machine-id>
```

- Output: `models/xxx.elmm` (AES-256-GCM, 8 MB chunks, tamper-proof) plus `license.key`
  (`key=`, optional `machine=`, optional `expires=`).
- Point `llm.model_path` at the `.elmm`; the server decrypts it to a private temp file at
  startup (~3 s for a 4B Q4 model) and deletes it when the service stops.
- Ship `license.key` next to `EchoLearnServer.exe`. Missing / wrong machine / expired license
  makes the model refuse to load, with a clear message.
- Limit: Python-level encryption stops "copy the file and use it", not a determined reverse
  engineer. For stronger protection use per-machine licenses (`--bind <id>`) or a native or
  online licensing scheme.

### Switching the chat model

- **GUI**: server window → *Model* → *Manage* → download, then *Use this model* → restart the service.
- **CLI**: `--model qwen2.5-3b-instruct-q4km` (id from [`assets/models.yaml`](assets/models.yaml)) or `--model-path D:/models/any.gguf`.
- The choice is stored in `settings.json` (`llm_model_id` / `llm_model_path`) and overrides `llm.model_path`.

## API in one minute

Full reference with curl / Python / C# / JavaScript samples: [`docs/API.md`](docs/API.md).

```bash
# health
curl http://127.0.0.1:8000/health

# text chat (JSON + base64 WAV)
curl -X POST http://127.0.0.1:8000/api/v1/chat/text \
     -H "Content-Type: application/json" \
     -d '{"session_id":"demo","text":"Hello, who are you?","voice":"female_young"}'

# text-to-speech export → tts.wav
curl -X POST "http://127.0.0.1:8000/api/v1/tts?binary=1" \
     -H "Content-Type: application/json" \
     -d '{"text":"The quick brown fox jumps over the lazy dog.","voice":"male_calm"}' -o tts.wav

# voice chat, streaming frames
curl -N -X POST "http://127.0.0.1:8000/api/v1/chat?session_id=demo&stream=1" \
     --data-binary "@question.wav" -o frames.bin
```

Streaming frame format (HTTP `?stream=1`, TCP and UDP): `[4-byte big-endian meta length][UTF-8 JSON meta][payload]`.

## Screenshots

| Client — light | Client — dark |
|---|---|
| ![client light](docs/images/en/client-light.png) | ![client dark](docs/images/en/client-dark.png) |

| Server — light | Server — dark |
|---|---|
| ![server light](docs/images/en/server-light.png) | ![server dark](docs/images/en/server-dark.png) |

| Model manager | TTS studio |
|---|---|
| ![model manager](docs/images/en/server-models.png) | ![tts](docs/images/en/tts-light.png) |

## Building standalone executables

```bat
scripts\build_server_exe.bat   :: dist_server\EchoLearnServer\EchoLearnServer.exe (onedir)
scripts\build_client_exe.bat   :: dist\EchoLearnClient.exe (onefile)
```

Keep the `models` folder next to `EchoLearnServer.exe`; the assets (`config*.yaml`, `assets/`) are copied automatically.

## Repository layout

```
EchoLearn/
├─ server/            # engine (STT→LLM→TTS), HTTP/TCP/UDP servers, tkinter GUI, model registry
├─ client/            # PyQt5 client + HTTP/TCP/UDP transports + help dialog
├─ shared/            # i18n (8 languages), theme, settings
├─ assets/            # i18n strings, voice references, model catalog, icons
├─ docs/API.md        # HTTP / TCP / UDP reference with samples
├─ unity/             # reference C# HTTP and TCP clients
├─ scripts/           # download_models.py, selftest.py, PyInstaller builders
├─ config*.yaml       # server presets (quality / 8 GB / lightweight)
└─ requirements.txt
```

## Credits

- [Qwen3](https://huggingface.co/Qwen) and [Qwen2.5](https://huggingface.co/Qwen) by the Qwen team, GGUF builds by [unsloth](https://huggingface.co/unsloth) and [bartowski](https://huggingface.co/bartowski)
- [faster-whisper](https://github.com/SYSTRAN/faster-whisper) and [CTranslate2](https://github.com/OpenNMT/CTranslate2)
- [CosyVoice](https://github.com/FunAudioLLM/CosyVoice) by FunAudioLLM, [Matcha-TTS](https://github.com/shivammehta25/Matcha-TTS)
- [Piper](https://github.com/rhasspy/piper) and [rhasspy/piper-voices](https://huggingface.co/rhasspy/piper-voices)
- [llama-cpp-python](https://github.com/abetlen/llama-cpp-python), [PyQt5](https://pypi.org/project/PyQt5/), [sv-ttk](https://github.com/rdbende/Sun-Valley-ttk-theme)

## License

[MIT](LICENSE)