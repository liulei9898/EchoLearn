# EchoLearn

**Vollständig offline: Spracheingabe → lokales LLM → Sprachausgabe. Keine Cloud, kein API-Key.**

[简体中文](README.zh-CN.md) · [繁體中文](README.zh-TW.md) · [English](README.md) · [日本語](README.ja.md) · [한국어](README.ko.md) · [Español](README.es.md) · [Français](README.fr.md) · **Deutsch**

![EchoLearn Desktop-Client](docs/images/de/client-light.png)

EchoLearn ist ein Desktop-Sprachassistent für einen einzelnen Windows-PC: **PyQt5-Client**, **tkinter-Serverfenster** und **FastAPI-HTTP-Dienst**, dazu **TCP / UDP** für Engines wie Unity. Erkennung, Dialog und Synthese laufen lokal – das Audio verlässt das Gerät nicht.

---

## Funktionen

- **Komplett offline**: faster-whisper (STT) → GGUF-Modell über llama.cpp → CosyVoice2 Zero-Shot-TTS, Piper als leichte Alternative.
- **Drei Protokolle, eine Engine**: HTTP `8000`, TCP `8001`, UDP `8002` – gleicher Ablauf, gleiche Frames.
- **Streaming satzweise**: `transcript → reply → (sentence + audio)* → end`, Untertitel und Audio gleichzeitig.
- **Nur-TTS-Export**: `POST /api/v1/tts?binary=1` liefert eine WAV-Datei ohne LLM.
- **6 Zero-Shot-Stimmen**: 5–20 s Referenzaudio in `assets/voices/voices.yaml` ablegen und eine Stimme ergänzen.
- **Hell / Dunkel** in Server und Client, Oberfläche in **8 Sprachen** (zh-CN, zh-TW, en, ja, ko, es, fr, de).
- **Modellverwaltung**: empfohlene GGUF-Liste, Downloads mit Wiederaufnahme (Spiegel zuerst) und Umschalten per Klick.
- **Modellwechsel im Client**: Dialogmodell und Sprachmodell (CosyVoice2 / Piper) direkt in der Client-Leiste umschalten und vergleichen.
- **Server-Extras**: Text-/Sprach-Selbsttest, Live-Log, Tray-Minimierung, automatischer Dienststart, gemerkte Einstellungen.
- **Unity-ready**: C#-Referenzclients in [`unity/`](unity).

## So funktioniert es

```mermaid
flowchart LR
    A["Mikrofon / WAV<br/>16 kHz Mono PCM16"] --> B["HTTP / TCP / UDP"]
    B --> C["faster-whisper<br/>Spracherkennung"]
    C --> D["GGUF-LLM<br/>Qwen3-4B-Instruct · llama.cpp"]
    D --> E["CosyVoice2 TTS<br/>Piper-Fallback"]
    E --> F["Wiedergabe im Client<br/>24 kHz PCM16 / WAV"]
```

## Voraussetzungen

| Punkt | Empfehlung |
|---|---|
| OS | Windows 10/11 (primär). Der HTTP/TCP/UDP-Server läuft auch unter Linux/macOS |
| Python | 3.11 |
| GPU | NVIDIA, 8 GB VRAM empfohlen (4 GB mit kleinem Modell; nur CPU ist möglich, aber langsam) |
| Speicher | ~10 GB für alle Modelle |
| Mikrofon | Für „Zum Sprechen halten“ nötig (optional) |

## Installation

```bash
git clone https://github.com/liulei9898/EchoLearn.git
cd EchoLearn

# 1) Python-3.11-Umgebung (conda oder venv)
conda create -n echolearn python=3.11 -y
conda activate echolearn

# 2) Basisabhängigkeiten
pip install -r requirements.txt

# 3) llama.cpp mit CUDA (fertiges Wheel, viel schneller als Selbstkompilieren)
#    https://github.com/abetlen/llama-cpp-python/releases
pip install llama_cpp_python-0.3.37-py3-none-win_amd64.whl
```

### CosyVoice2-Quellcode und Abhängigkeiten (natürliche Stimme)

```bash
git clone https://github.com/FunAudioLLM/CosyVoice.git third_party/CosyVoice-main
cd third_party/CosyVoice-main
git submodule update --init --recursive      # holt Matcha-TTS
cd ../..
scripts\install_cosyvoice_deps.bat           # torch (CUDA) + Laufzeitabhängigkeiten
```

> Wenn nur die leichte Piper-Stimme genutzt wird, diesen Schritt überspringen und `config.8gb-lite.yaml` verwenden.

### Modelle herunterladen

| Rolle | Modell | HuggingFace | Größe |
|---|---|---|---|
| LLM (Standard) | Qwen3-4B-Instruct-2507 · Q4_K_M | [unsloth/Qwen3-4B-Instruct-2507-GGUF](https://huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF) | 2,33 GB |
| LLM (klein) | Qwen2.5-0.5B-Instruct · Q4_K_M | [bartowski/Qwen2.5-0.5B-Instruct-GGUF](https://huggingface.co/bartowski/Qwen2.5-0.5B-Instruct-GGUF) | 0,37 GB |
| LLM | Qwen2.5-1.5B-Instruct · Q4_K_M | [bartowski/Qwen2.5-1.5B-Instruct-GGUF](https://huggingface.co/bartowski/Qwen2.5-1.5B-Instruct-GGUF) | 0,92 GB |
| LLM | Qwen2.5-3B-Instruct · Q4_K_M | [bartowski/Qwen2.5-3B-Instruct-GGUF](https://huggingface.co/bartowski/Qwen2.5-3B-Instruct-GGUF) | 1,80 GB |
| LLM | Qwen2.5-7B-Instruct · Q4_K_M | [bartowski/Qwen2.5-7B-Instruct-GGUF](https://huggingface.co/bartowski/Qwen2.5-7B-Instruct-GGUF) | 4,36 GB |
| LLM | Qwen2.5-14B-Instruct · Q4_K_M | [bartowski/Qwen2.5-14B-Instruct-GGUF](https://huggingface.co/bartowski/Qwen2.5-14B-Instruct-GGUF) | 8,37 GB |
| LLM | Phi-3.5-mini-instruct · Q4_K_M | [bartowski/Phi-3.5-mini-instruct-GGUF](https://huggingface.co/bartowski/Phi-3.5-mini-instruct-GGUF) | 2,23 GB |
| LLM | Llama-3.2-3B-Instruct · Q4_K_M | [bartowski/Llama-3.2-3B-Instruct-GGUF](https://huggingface.co/bartowski/Llama-3.2-3B-Instruct-GGUF) | 1,88 GB |
| STT | faster-whisper large-v3-turbo (CT2) | [deepdml/faster-whisper-large-v3-turbo-ct2](https://huggingface.co/deepdml/faster-whisper-large-v3-turbo-ct2) | ~1,6 GB |
| TTS (natürlich) | CosyVoice2-0.5B | [FunAudioLLM/CosyVoice2-0.5B](https://huggingface.co/FunAudioLLM/CosyVoice2-0.5B) · [ModelScope iic/CosyVoice2-0.5B](https://modelscope.cn/models/iic/CosyVoice2-0.5B) | ~2 GB |
| TTS (leicht) | Piper `zh_CN-huayan-medium` | [rhasspy/piper-voices](https://huggingface.co/rhasspy/piper-voices/tree/main/zh/zh_CN/huayan/medium) | 63 MB |

Zwei Wege:

```bash
# A) ein Befehl (hf-mirror zuerst, CosyVoice über ModelScope)
python scripts/download_models.py             # alles
python scripts/download_models.py --only llm  # nur das Standard-LLM

# B) manuell an diese Pfade
#    models/Qwen3-4B-Instruct-2507-Q4_K_M.gguf
#    models/whisper/faster-whisper-large-v3-turbo/
#    models/CosyVoice2-0.5B/
#    models/piper/zh_CN-huayan-medium.onnx (+ .onnx.json)
```

Modelldateien sind **nicht** im Repository enthalten (siehe `.gitignore`).

## Starten

```bash
# Server: HTTP + TCP + UDP (Standardkonfiguration config.8gb.yaml)
python -m server.main --config config.8gb.yaml --protocol http,tcp,udp

# unter Windows auch per run_server.bat / run_client.bat
python client/client_qt.py
```

Das Serverfenster startet den Dienst automatisch (`--no-autostart` deaktiviert das). Beim ersten Start werden die Modelle in den VRAM geladen: 10–60 s.

| Konfiguration | STT | TTS | VRAM | Einsatz |
|---|---|---|---|---|
| `config.yaml` | large-v3-turbo | CosyVoice2 (fp32) | 12 GB+ | beste Qualität |
| `config.8gb.yaml` | large-v3-turbo | CosyVoice2 (fp16) | 8 GB | Standard |
| `config.8gb-lite.yaml` | large-v3-turbo | Piper | 6 GB | schnellster Start, ohne CosyVoice |

### Dialogmodell wechseln

- **GUI**: Serverfenster → „Modell“ → „Verwalten“ → herunterladen → „Dieses Modell verwenden“ → Dienst neu starten.
- **CLI**: `--model qwen2.5-3b-instruct-q4km` (ID aus [`assets/models.yaml`](assets/models.yaml)) oder `--model-path D:/models/xxx.gguf`.
- Die Auswahl liegt in `settings.json` (`llm_model_id` / `llm_model_path`) und überschreibt `llm.model_path`.

## API in einer Minute

Vollständige Referenz (curl / Python / C# / JavaScript): [`docs/API.md`](docs/API.md).

```bash
# Status
curl http://127.0.0.1:8000/health

# Textdialog (JSON + WAV als Base64)
curl -X POST http://127.0.0.1:8000/api/v1/chat/text \
     -H "Content-Type: application/json" \
     -d '{"session_id":"demo","text":"Hallo, stell dich vor","voice":"female_young"}'

# nur TTS exportieren → tts.wav
curl -X POST "http://127.0.0.1:8000/api/v1/tts?binary=1" \
     -H "Content-Type: application/json" \
     -d '{"text":"Hallo, wie geht es dir?","voice":"male_calm"}' -o tts.wav

# Sprachdialog mit Streaming-Frames
curl -N -X POST "http://127.0.0.1:8000/api/v1/chat?session_id=demo&stream=1" \
     --data-binary "@question.wav" -o frames.bin
```

Streaming-Frame (HTTP `?stream=1`, TCP und UDP): `[4 Byte BE Meta-Länge][UTF-8 JSON Meta][Payload]`.

## Screenshots

| Client · hell | Client · dunkel |
|---|---|
| ![client light](docs/images/de/client-light.png) | ![client dark](docs/images/de/client-dark.png) |

| Server · hell | Server · dunkel |
|---|---|
| ![server light](docs/images/de/server-light.png) | ![server dark](docs/images/de/server-dark.png) |

| Modellverwaltung | TTS-Studio |
|---|---|
| ![model manager](docs/images/de/server-models.png) | ![tts](docs/images/de/tts-light.png) |

## EXE bauen

```bat
scripts\build_server_exe.bat   :: dist_server\EchoLearnServer\EchoLearnServer.exe (Ordner)
scripts\build_client_exe.bat   :: dist\EchoLearnClient.exe (Einzeldatei)
```

Den Ordner `models` neben `EchoLearnServer.exe` legen; `config*.yaml` und `assets/` werden automatisch kopiert.

## Projektstruktur

```
EchoLearn/
├─ server/            # Pipeline (STT→LLM→TTS), HTTP/TCP/UDP, tkinter-GUI, Modellkatalog
├─ client/            # PyQt5-Client + Transporte + Hilfefenster
├─ shared/            # i18n (8 Sprachen), Themes, lokale Einstellungen
├─ assets/            # Texte, Referenzstimmen, Katalog, Icons
├─ docs/API.md        # HTTP / TCP / UDP-Referenz mit Beispielen
├─ unity/             # C#-Referenzclients (HTTP / TCP)
├─ scripts/           # download_models.py, selftest.py, PyInstaller-Skripte
├─ config*.yaml       # Server-Presets (Qualität / 8 GB / leicht)
└─ requirements.txt
```

## Danksagung

- [Qwen3](https://huggingface.co/Qwen) und [Qwen2.5](https://huggingface.co/Qwen), GGUF-Builds von [unsloth](https://huggingface.co/unsloth) und [bartowski](https://huggingface.co/bartowski)
- [faster-whisper](https://github.com/SYSTRAN/faster-whisper) und [CTranslate2](https://github.com/OpenNMT/CTranslate2)
- [CosyVoice](https://github.com/FunAudioLLM/CosyVoice) (FunAudioLLM), [Matcha-TTS](https://github.com/shivammehta25/Matcha-TTS)
- [Piper](https://github.com/rhasspy/piper) und [rhasspy/piper-voices](https://huggingface.co/rhasspy/piper-voices)
- [llama-cpp-python](https://github.com/abetlen/llama-cpp-python), [PyQt5](https://pypi.org/project/PyQt5/), [sv-ttk](https://github.com/rdbende/Sun-Valley-ttk-theme)

## Lizenz

[MIT](LICENSE)