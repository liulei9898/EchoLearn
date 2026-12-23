# EchoLearn · 回聲學堂

**完全離線的語音對話：語音辨識 → 本機大模型 → 語音合成，不連網、不需要 API Key。**

[简体中文](README.zh-CN.md) · **繁體中文** · [English](README.md) · [日本語](README.ja.md) · [한국어](README.ko.md) · [Español](README.es.md) · [Français](README.fr.md) · [Deutsch](README.de.md)

![EchoLearn 桌面用戶端](docs/images/zh-TW/client-light.png)

EchoLearn 是一套可在單台 Windows 電腦獨立運行的桌面語音助理：**PyQt5 用戶端** + **tkinter 伺服器介面** + **FastAPI HTTP 服務**，另提供 **TCP / UDP** 介面，方便 Unity 等引擎呼叫。辨識、對話、合成全部在本機完成，音訊不會離開裝置。

---

## 主要特色

- **全流程離線**：faster-whisper 辨識 → llama.cpp 載入 GGUF 大模型 → CosyVoice2 零樣本合成，Piper 作為輕量後備。
- **三種協定、一套引擎**：HTTP `8000`、TCP `8001`、UDP `8002`，訊框格式與流程完全一致。
- **逐句串流**：`transcript → reply → (sentence + audio)* → end`，邊說邊出字幕、邊播放。
- **純 TTS 匯出**：`POST /api/v1/tts?binary=1` 直接取得 WAV，不經過大模型。
- **6 種零樣本人聲**：在 `assets/voices/voices.yaml` 放一段 5~20 秒參考音訊即可新增音色。
- **明暗雙主題**（伺服器 + 用戶端），介面支援 **8 種語言**（zh-CN、zh-TW、en、ja、ko、es、fr、de）。
- **模型管理**：內建推薦 GGUF 清單，支援鏡像優先下載、斷點續傳、一鍵切換。
- **用戶端直接換模型**：連線成功後可在用戶端下拉切換對話模型與語音模型（CosyVoice2 / Piper），方便比較試聽。
- **伺服器增強**：內建文字/語音自我測試、即時日誌、系統匣最小化、開啟介面即啟動服務、記住上次設定。
- **可直接整合 Unity**：`unity/` 提供 C# HTTP 與 TCP 參考用戶端。

## 運作流程

```mermaid
flowchart LR
    A["麥克風 / WAV<br/>16 kHz 單聲道 PCM16"] --> B["HTTP / TCP / UDP"]
    B --> C["faster-whisper<br/>語音辨識"]
    C --> D["GGUF 大模型<br/>Qwen3-4B-Instruct · llama.cpp"]
    D --> E["CosyVoice2 合成<br/>Piper 後備"]
    E --> F["用戶端播放<br/>24 kHz PCM16 / WAV"]
```

## 環境需求

| 項目 | 建議 |
|---|---|
| 系統 | Windows 10/11（主要支援）；伺服器端 HTTP/TCP/UDP 亦可執行於 Linux/macOS |
| Python | 3.11 |
| 顯示卡 | NVIDIA，建議 8 GB 顯示記憶體（4 GB 可換小模型，純 CPU 亦可但較慢） |
| 磁碟 | 全部模型約 10 GB |
| 麥克風 | 用戶端按住說話需要（可選） |

## 安裝

```bash
git clone https://github.com/liulei9898/EchoLearn.git
cd EchoLearn

# 1) Python 3.11 環境（conda 或 venv）
conda create -n echolearn python=3.11 -y
conda activate echolearn

# 2) 基礎依賴
pip install -r requirements.txt

# 3) CUDA 版 llama.cpp（預編譯 wheel，比自行編譯快很多）
#    https://github.com/abetlen/llama-cpp-python/releases
pip install llama_cpp_python-0.3.37-py3-none-win_amd64.whl
```

### CosyVoice2 原始碼與依賴（自然女聲）

```bash
git clone https://github.com/FunAudioLLM/CosyVoice.git third_party/CosyVoice-main
cd third_party/CosyVoice-main
git submodule update --init --recursive      # 取得 Matcha-TTS
cd ../..
scripts\install_cosyvoice_deps.bat           # 安裝 CUDA 版 torch 與執行依賴
```

> 只用輕量 Piper 音色可跳過此步，直接使用 `config.8gb-lite.yaml`。

### 下載模型

| 用途 | 模型 | HuggingFace | 大小 |
|---|---|---|---|
| 對話（預設） | Qwen3-4B-Instruct-2507 · Q4_K_M | [unsloth/Qwen3-4B-Instruct-2507-GGUF](https://huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF) | 2.33 GB |
| 對話（最小） | Qwen2.5-0.5B-Instruct · Q4_K_M | [bartowski/Qwen2.5-0.5B-Instruct-GGUF](https://huggingface.co/bartowski/Qwen2.5-0.5B-Instruct-GGUF) | 0.37 GB |
| 對話 | Qwen2.5-1.5B-Instruct · Q4_K_M | [bartowski/Qwen2.5-1.5B-Instruct-GGUF](https://huggingface.co/bartowski/Qwen2.5-1.5B-Instruct-GGUF) | 0.92 GB |
| 對話 | Qwen2.5-3B-Instruct · Q4_K_M | [bartowski/Qwen2.5-3B-Instruct-GGUF](https://huggingface.co/bartowski/Qwen2.5-3B-Instruct-GGUF) | 1.80 GB |
| 對話 | Qwen2.5-7B-Instruct · Q4_K_M | [bartowski/Qwen2.5-7B-Instruct-GGUF](https://huggingface.co/bartowski/Qwen2.5-7B-Instruct-GGUF) | 4.36 GB |
| 對話 | Qwen2.5-14B-Instruct · Q4_K_M | [bartowski/Qwen2.5-14B-Instruct-GGUF](https://huggingface.co/bartowski/Qwen2.5-14B-Instruct-GGUF) | 8.37 GB |
| 對話 | Phi-3.5-mini-instruct · Q4_K_M | [bartowski/Phi-3.5-mini-instruct-GGUF](https://huggingface.co/bartowski/Phi-3.5-mini-instruct-GGUF) | 2.23 GB |
| 對話 | Llama-3.2-3B-Instruct · Q4_K_M | [bartowski/Llama-3.2-3B-Instruct-GGUF](https://huggingface.co/bartowski/Llama-3.2-3B-Instruct-GGUF) | 1.88 GB |
| 辨識 | faster-whisper large-v3-turbo (CT2) | [deepdml/faster-whisper-large-v3-turbo-ct2](https://huggingface.co/deepdml/faster-whisper-large-v3-turbo-ct2) | ~1.6 GB |
| 合成（自然） | CosyVoice2-0.5B | [FunAudioLLM/CosyVoice2-0.5B](https://huggingface.co/FunAudioLLM/CosyVoice2-0.5B) · [ModelScope iic/CosyVoice2-0.5B](https://modelscope.cn/models/iic/CosyVoice2-0.5B) | ~2 GB |
| 合成（輕量） | Piper `zh_CN-huayan-medium` | [rhasspy/piper-voices](https://huggingface.co/rhasspy/piper-voices/tree/main/zh/zh_CN/huayan/medium) | 63 MB |

兩種下載方式：

```bash
# A) 一行指令（優先 hf-mirror，CosyVoice 走 ModelScope）
python scripts/download_models.py             # 全部
python scripts/download_models.py --only llm  # 只下預設大模型

# B) 手動放到以下位置
#    models/Qwen3-4B-Instruct-2507-Q4_K_M.gguf
#    models/whisper/faster-whisper-large-v3-turbo/
#    models/CosyVoice2-0.5B/
#    models/piper/zh_CN-huayan-medium.onnx（含 .onnx.json）
```

模型檔案**不隨倉庫分發**（見 `.gitignore`）。

## 執行

```bash
# 伺服器：同時開啟 HTTP + TCP + UDP（預設 config.8gb.yaml）
python -m server.main --config config.8gb.yaml --protocol http,tcp,udp

# Windows 也可直接雙擊 run_server.bat / run_client.bat
python client/client_qt.py
```

伺服器介面開啟後會自動啟動服務（`EchoLearnServer.exe --no-autostart` 可停用）。首次啟動需將模型載入顯示記憶體，通常 10~60 秒。

| 設定檔 | 辨識 | 合成 | 顯示記憶體 | 適用場景 |
|---|---|---|---|---|
| `config.yaml` | large-v3-turbo | CosyVoice2 (fp32) | 12 GB+ | 最佳音質 |
| `config.8gb.yaml` | large-v3-turbo | CosyVoice2 (fp16) | 8 GB | 預設 |
| `config.8gb-lite.yaml` | large-v3-turbo | Piper | 6 GB | 啟動最快、免裝 CosyVoice |

### 切換對話大模型

- **介面**：伺服器視窗 →「模型」→「管理」→ 下載後按「使用此模型」→ 重新啟動服務。
- **命令列**：`--model qwen2.5-3b-instruct-q4km`（清單 id，見 [`assets/models.yaml`](assets/models.yaml)）或 `--model-path D:/models/xxx.gguf`。
- 選擇結果寫入 `settings.json` 的 `llm_model_id` / `llm_model_path`，啟動時覆蓋 `llm.model_path`。

## 一分鐘串接 API

完整說明（curl / Python / C# / JavaScript）：[`docs/API.md`](docs/API.md)。

```bash
# 健康檢查
curl http://127.0.0.1:8000/health

# 文字對話（回傳 JSON + base64 WAV）
curl -X POST http://127.0.0.1:8000/api/v1/chat/text \
     -H "Content-Type: application/json" \
     -d '{"session_id":"demo","text":"你好，介紹一下你自己","voice":"female_young"}'

# 純語音合成匯出 → tts.wav
curl -X POST "http://127.0.0.1:8000/api/v1/tts?binary=1" \
     -H "Content-Type: application/json" \
     -d '{"text":"同學們，過馬路一定要走斑馬線。","voice":"kid_safety"}' -o tts.wav

# 語音對話（串流訊框）
curl -N -X POST "http://127.0.0.1:8000/api/v1/chat?session_id=demo&stream=1" \
     --data-binary "@question.wav" -o frames.bin
```

串流訊框格式（HTTP `?stream=1` 與 TCP、UDP 相同）：`[4 位元組大端 meta 長度][UTF-8 JSON meta][payload]`。

## 介面截圖

| 用戶端 · 淺色 | 用戶端 · 深色 |
|---|---|
| ![用戶端淺色](docs/images/zh-TW/client-light.png) | ![用戶端深色](docs/images/zh-TW/client-dark.png) |

| 伺服器 · 淺色 | 伺服器 · 深色 |
|---|---|
| ![伺服器淺色](docs/images/zh-TW/server-light.png) | ![伺服器深色](docs/images/zh-TW/server-dark.png) |

| 模型管理 | 語音合成台 |
|---|---|
| ![模型管理](docs/images/zh-TW/server-models.png) | ![語音合成](docs/images/zh-TW/tts-light.png) |

## 打包為獨立 exe

```bat
scripts\build_server_exe.bat   :: dist_server\EchoLearnServer\EchoLearnServer.exe（目錄模式）
scripts\build_client_exe.bat   :: dist\EchoLearnClient.exe（單一檔案）
```

將 `models` 目錄放在 `EchoLearnServer.exe` 旁即可；`config*.yaml` 與 `assets/` 會自動複製。

## 目錄結構

```
EchoLearn/
├─ server/            # 推論流程（STT→LLM→TTS）、HTTP/TCP/UDP 服務、tkinter 介面、模型清單
├─ client/            # PyQt5 用戶端 + 三種傳輸 + 說明視窗
├─ shared/            # 多語言（8 種）、明暗主題、本機設定
├─ assets/            # 詞條、參考人聲、模型清單、圖示
├─ docs/API.md        # HTTP / TCP / UDP 介面文件與範例
├─ unity/             # C# HTTP / TCP 參考用戶端
├─ scripts/           # download_models.py、selftest.py、PyInstaller 打包腳本
├─ config*.yaml       # 三套伺服器預設（高音質 / 8GB / 輕量）
└─ requirements.txt
```

## 致謝

- [Qwen3](https://huggingface.co/Qwen)、[Qwen2.5](https://huggingface.co/Qwen)：通義千問團隊；GGUF 由 [unsloth](https://huggingface.co/unsloth)、[bartowski](https://huggingface.co/bartowski) 提供
- [faster-whisper](https://github.com/SYSTRAN/faster-whisper) 與 [CTranslate2](https://github.com/OpenNMT/CTranslate2)
- [CosyVoice](https://github.com/FunAudioLLM/CosyVoice)（FunAudioLLM）、[Matcha-TTS](https://github.com/shivammehta25/Matcha-TTS)
- [Piper](https://github.com/rhasspy/piper) 與 [rhasspy/piper-voices](https://huggingface.co/rhasspy/piper-voices)
- [llama-cpp-python](https://github.com/abetlen/llama-cpp-python)、[PyQt5](https://pypi.org/project/PyQt5/)、[sv-ttk](https://github.com/rdbende/Sun-Valley-ttk-theme)

## 授權

[MIT](LICENSE)