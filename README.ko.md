# EchoLearn (에코학당)

**완전 오프라인 음성 대화 — 음성 인식 → 로컬 LLM → 음성 합성. 클라우드도 API 키도 필요 없습니다.**

[简体中文](README.zh-CN.md) · [繁體中文](README.zh-TW.md) · [English](README.md) · [日本語](README.ja.md) · **한국어** · [Español](README.es.md) · [Français](README.fr.md) · [Deutsch](README.de.md)

![EchoLearn 데스크톱 클라이언트](docs/images/ko/client-light.png)

EchoLearn은 Windows PC 한 대에서 완결되는 데스크톱 음성 비서입니다. **PyQt5 클라이언트**, **tkinter 서버 화면**, **FastAPI HTTP 서비스**와 함께 Unity 등에서 쓸 수 있는 **TCP / UDP**를 제공합니다. 인식·대화·합성이 모두 로컬에서 실행되므로 음성이 기기 밖으로 나가지 않습니다.

---

## 주요 기능

- **완전 오프라인 파이프라인**: faster-whisper 인식 → llama.cpp GGUF 모델 → CosyVoice2 제로샷 합성(Piper는 경량 대체).
- **세 가지 프로토콜, 하나의 엔진**: HTTP `8000`, TCP `8001`, UDP `8002`. 프레임 형식과 처리 순서가 동일합니다.
- **문장 단위 스트리밍**: `transcript → reply → (sentence + audio)* → end`. 자막과 음성이 동시에 도착합니다.
- **TTS 단독 내보내기**: `POST /api/v1/tts?binary=1` 로 LLM 없이 WAV를 받습니다.
- **6가지 제로샷 음성**: `assets/voices/voices.yaml` 에 5~20초 참조 음성을 넣으면 음성을 추가할 수 있습니다.
- **라이트/다크 테마**(서버·클라이언트 모두), UI **8개 언어**(zh-CN, zh-TW, en, ja, ko, es, fr, de).
- **모델 관리**: 추천 GGUF 목록, 미러 우선 다운로드, 이어받기, 원클릭 전환.
- **클라이언트에서 모델 전환**: 연결 후 클라이언트 드롭다운으로 대화 모델과 음성 모델(CosyVoice2 / Piper)을 전환해 비교할 수 있습니다.
- **서버 기능**: 텍스트/음성 자가 테스트, 실시간 로그, 트레이 최소화, 화면 실행 시 자동 서비스 시작, 마지막 설정 기억.
- **Unity 연동**: `unity/` 에 C# HTTP / TCP 참조 클라이언트 제공.

## 동작 방식

```mermaid
flowchart LR
    A["마이크 / WAV<br/>16 kHz 모노 PCM16"] --> B["HTTP / TCP / UDP"]
    B --> C["faster-whisper<br/>음성 인식"]
    C --> D["GGUF LLM<br/>Qwen3-4B-Instruct · llama.cpp"]
    D --> E["CosyVoice2 합성<br/>Piper 대체"]
    E --> F["클라이언트 재생<br/>24 kHz PCM16 / WAV"]
```

## 요구 사항

| 항목 | 권장 |
|---|---|
| OS | Windows 10/11(주 지원). HTTP/TCP/UDP 서버는 Linux/macOS에서도 동작 |
| Python | 3.11 |
| GPU | NVIDIA, VRAM 8 GB 권장(4 GB면 소형 모델, CPU만으로도 가능하지만 느림) |
| 디스크 | 전체 모델 약 10 GB |
| 마이크 | 클라이언트의 눌러서 말하기 기능에 필요(선택) |

## 설치

```bash
git clone https://github.com/liulei9898/EchoLearn.git
cd EchoLearn

# 1) Python 3.11 환경 (conda 또는 venv)
conda create -n echolearn python=3.11 -y
conda activate echolearn

# 2) 기본 의존성
pip install -r requirements.txt

# 3) CUDA 버전 llama.cpp (미리 빌드된 wheel 권장)
#    https://github.com/abetlen/llama-cpp-python/releases
pip install llama_cpp_python-0.3.37-py3-none-win_amd64.whl
```

### CosyVoice2 소스와 의존성(자연스러운 여성 음성)

```bash
git clone https://github.com/FunAudioLLM/CosyVoice.git third_party/CosyVoice-main
cd third_party/CosyVoice-main
git submodule update --init --recursive      # Matcha-TTS 가져오기
cd ../..
scripts\install_cosyvoice_deps.bat           # CUDA torch 및 런타임 의존성 설치
```

> 경량 Piper 음성만 쓴다면 이 단계를 건너뛰고 `config.8gb-lite.yaml` 을 사용하세요.

### 모델 다운로드

| 용도 | 모델 | HuggingFace | 크기 |
|---|---|---|---|
| 대화(기본) | Qwen3-4B-Instruct-2507 · Q4_K_M | [unsloth/Qwen3-4B-Instruct-2507-GGUF](https://huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF) | 2.33 GB |
| 대화(최소) | Qwen2.5-0.5B-Instruct · Q4_K_M | [bartowski/Qwen2.5-0.5B-Instruct-GGUF](https://huggingface.co/bartowski/Qwen2.5-0.5B-Instruct-GGUF) | 0.37 GB |
| 대화 | Qwen2.5-1.5B-Instruct · Q4_K_M | [bartowski/Qwen2.5-1.5B-Instruct-GGUF](https://huggingface.co/bartowski/Qwen2.5-1.5B-Instruct-GGUF) | 0.92 GB |
| 대화 | Qwen2.5-3B-Instruct · Q4_K_M | [bartowski/Qwen2.5-3B-Instruct-GGUF](https://huggingface.co/bartowski/Qwen2.5-3B-Instruct-GGUF) | 1.80 GB |
| 대화 | Qwen2.5-7B-Instruct · Q4_K_M | [bartowski/Qwen2.5-7B-Instruct-GGUF](https://huggingface.co/bartowski/Qwen2.5-7B-Instruct-GGUF) | 4.36 GB |
| 대화 | Qwen2.5-14B-Instruct · Q4_K_M | [bartowski/Qwen2.5-14B-Instruct-GGUF](https://huggingface.co/bartowski/Qwen2.5-14B-Instruct-GGUF) | 8.37 GB |
| 대화 | Phi-3.5-mini-instruct · Q4_K_M | [bartowski/Phi-3.5-mini-instruct-GGUF](https://huggingface.co/bartowski/Phi-3.5-mini-instruct-GGUF) | 2.23 GB |
| 대화 | Llama-3.2-3B-Instruct · Q4_K_M | [bartowski/Llama-3.2-3B-Instruct-GGUF](https://huggingface.co/bartowski/Llama-3.2-3B-Instruct-GGUF) | 1.88 GB |
| 인식 | faster-whisper large-v3-turbo (CT2) | [deepdml/faster-whisper-large-v3-turbo-ct2](https://huggingface.co/deepdml/faster-whisper-large-v3-turbo-ct2) | 약 1.6 GB |
| 합성(자연) | CosyVoice2-0.5B | [FunAudioLLM/CosyVoice2-0.5B](https://huggingface.co/FunAudioLLM/CosyVoice2-0.5B) · [ModelScope iic/CosyVoice2-0.5B](https://modelscope.cn/models/iic/CosyVoice2-0.5B) | 약 2 GB |
| 합성(경량) | Piper `zh_CN-huayan-medium` | [rhasspy/piper-voices](https://huggingface.co/rhasspy/piper-voices/tree/main/zh/zh_CN/huayan/medium) | 63 MB |

다운로드 방법 두 가지:

```bash
# A) 명령 한 줄 (hf-mirror 우선, CosyVoice는 ModelScope)
python scripts/download_models.py             # 전체
python scripts/download_models.py --only llm  # 기본 LLM만

# B) 직접 배치
#    models/Qwen3-4B-Instruct-2507-Q4_K_M.gguf
#    models/whisper/faster-whisper-large-v3-turbo/
#    models/CosyVoice2-0.5B/
#    models/piper/zh_CN-huayan-medium.onnx (+ .onnx.json)
```

모델 파일은 **저장소에 포함되지 않습니다**(`.gitignore` 참고).

## 실행

```bash
# 서버: HTTP + TCP + UDP 동시 시작 (기본 config.8gb.yaml)
python -m server.main --config config.8gb.yaml --protocol http,tcp,udp

# Windows에서는 run_server.bat / run_client.bat 더블클릭도 가능
python client/client_qt.py
```

서버 화면을 열면 서비스가 자동 시작됩니다(`--no-autostart` 로 해제). 첫 실행은 모델을 VRAM에 올리므로 10~60초 걸립니다.

| 설정 파일 | 인식 | 합성 | VRAM | 용도 |
|---|---|---|---|---|
| `config.yaml` | large-v3-turbo | CosyVoice2 (fp32) | 12 GB+ | 최고 음질 |
| `config.8gb.yaml` | large-v3-turbo | CosyVoice2 (fp16) | 8 GB | 기본 |
| `config.8gb-lite.yaml` | large-v3-turbo | Piper | 6 GB | 가장 빠른 시작, CosyVoice 불필요 |

### 대화 모델 전환

- **GUI**: 서버 창 → "모델" → "관리" → 다운로드 후 "이 모델 사용" → 서비스 재시작.
- **CLI**: `--model qwen2.5-3b-instruct-q4km`([`assets/models.yaml`](assets/models.yaml) 의 id) 또는 `--model-path D:/models/xxx.gguf`.
- 선택 결과는 `settings.json` 의 `llm_model_id` / `llm_model_path` 에 저장되어 시작 시 `llm.model_path` 를 덮어씁니다.

## 1분 API 사용법

자세한 내용(curl / Python / C# / JavaScript): [`docs/API.md`](docs/API.md).

```bash
# 상태 확인
curl http://127.0.0.1:8000/health

# 텍스트 대화 (JSON + base64 WAV)
curl -X POST http://127.0.0.1:8000/api/v1/chat/text \
     -H "Content-Type: application/json" \
     -d '{"session_id":"demo","text":"안녕, 자기소개 해줘","voice":"female_young"}'

# 음성 합성만 → tts.wav
curl -X POST "http://127.0.0.1:8000/api/v1/tts?binary=1" \
     -H "Content-Type: application/json" \
     -d '{"text":"안녕하세요, 오늘 날씨가 좋네요.","voice":"male_calm"}' -o tts.wav

# 음성 대화 (스트리밍 프레임)
curl -N -X POST "http://127.0.0.1:8000/api/v1/chat?session_id=demo&stream=1" \
     --data-binary "@question.wav" -o frames.bin
```

스트리밍 프레임(HTTP `?stream=1`, TCP, UDP 공통): `[4바이트 BE meta 길이][UTF-8 JSON meta][payload]`.

## 스크린샷

| 클라이언트 · 라이트 | 클라이언트 · 다크 |
|---|---|
| ![client light](docs/images/ko/client-light.png) | ![client dark](docs/images/ko/client-dark.png) |

| 서버 · 라이트 | 서버 · 다크 |
|---|---|
| ![server light](docs/images/ko/server-light.png) | ![server dark](docs/images/ko/server-dark.png) |

| 모델 관리 | 음성 합성 |
|---|---|
| ![model manager](docs/images/ko/server-models.png) | ![tts](docs/images/ko/tts-light.png) |

## 단독 exe 빌드

```bat
scripts\build_server_exe.bat   :: dist_server\EchoLearnServer\EchoLearnServer.exe (폴더 형식)
scripts\build_client_exe.bat   :: dist\EchoLearnClient.exe (단일 파일)
```

`models` 폴더를 `EchoLearnServer.exe` 옆에 두세요(`config*.yaml` 과 `assets/` 는 자동 복사).

## 디렉터리 구조

```
EchoLearn/
├─ server/            # 추론 파이프라인(STT→LLM→TTS), HTTP/TCP/UDP, tkinter 화면, 모델 관리
├─ client/            # PyQt5 클라이언트 + 3가지 전송 + 도움말 창
├─ shared/            # 다국어(8개), 테마, 로컬 설정
├─ assets/            # 문구, 참조 음성, 모델 목록, 아이콘
├─ docs/API.md        # HTTP / TCP / UDP 문서와 예제
├─ unity/             # C# HTTP / TCP 참조 클라이언트
├─ scripts/           # download_models.py, selftest.py, PyInstaller 스크립트
├─ config*.yaml       # 서버 프리셋(고음질 / 8GB / 경량)
└─ requirements.txt
```

## 감사의 글

- [Qwen3](https://huggingface.co/Qwen) / [Qwen2.5](https://huggingface.co/Qwen)(Qwen 팀), GGUF 빌드는 [unsloth](https://huggingface.co/unsloth) 와 [bartowski](https://huggingface.co/bartowski)
- [faster-whisper](https://github.com/SYSTRAN/faster-whisper) 와 [CTranslate2](https://github.com/OpenNMT/CTranslate2)
- [CosyVoice](https://github.com/FunAudioLLM/CosyVoice)(FunAudioLLM), [Matcha-TTS](https://github.com/shivammehta25/Matcha-TTS)
- [Piper](https://github.com/rhasspy/piper) 와 [rhasspy/piper-voices](https://huggingface.co/rhasspy/piper-voices)
- [llama-cpp-python](https://github.com/abetlen/llama-cpp-python), [PyQt5](https://pypi.org/project/PyQt5/), [sv-ttk](https://github.com/rdbende/Sun-Valley-ttk-theme)

## 라이선스

[MIT](LICENSE)