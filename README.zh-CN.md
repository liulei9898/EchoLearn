# EchoLearn · 回声学堂

**纯离线语音对话：语音识别 → 本地大模型 → 语音合成，不联网、不需要 API Key。**

**简体中文** · [繁體中文](README.zh-TW.md) · [English](README.md) · [日本語](README.ja.md) · [한국어](README.ko.md) · [Español](README.es.md) · [Français](README.fr.md) · [Deutsch](README.de.md)

![EchoLearn 桌面客户端](docs/images/zh-CN/client-light.png)

EchoLearn 是一套可以在一台 Windows 电脑上独立运行的桌面语音助手：**PyQt5 客户端** + **tkinter 服务端界面** + **FastAPI HTTP 服务**，另外提供 **TCP / UDP** 接入，方便 Unity 等引擎调用。识别、对话、合成全部在本机完成，音频不会离开设备。

---

## 主要特性

- **全链路离线**：faster-whisper 识别 → llama.cpp 加载 GGUF 大模型 → CosyVoice2 零样本合成，Piper 作为轻量后备。
- **三种协议，一套引擎**：HTTP `8000`、TCP `8001`、UDP `8002`，帧格式与流程完全一致。
- **逐句流式**：`transcript → reply → (sentence + audio)* → end`，边说边出字幕、边播放。
- **纯 TTS 导出**：`POST /api/v1/tts?binary=1` 直接拿到 WAV，不经过大模型。
- **6 种零样本人声**：往 `assets/voices/voices.yaml` 放一段 5~20 秒参考音频即可新增音色。
- **明暗双皮肤**（服务端 + 客户端），界面支持 **8 种语言**（zh-CN、zh-TW、en、ja、ko、es、fr、de）。
- **模型管理**：内置推荐 GGUF 清单，支持镜像优先下载、断点续传、一键切换。
- **客户端直接换模型**：连接成功后可在客户端下拉切换对话模型与语音模型（CosyVoice2 / Piper），方便对比试听。
- **服务端增强**：内置文字/语音自测、实时日志、托盘最小化、界面启动即拉起服务、记忆上次配置。
- **Unity 可用**：`unity/` 目录提供 C# HTTP 与 TCP 参考客户端。

## 工作流程

```mermaid
flowchart LR
    A["麦克风 / WAV<br/>16 kHz 单声道 PCM16"] --> B["HTTP / TCP / UDP"]
    B --> C["faster-whisper<br/>语音识别"]
    C --> D["GGUF 大模型<br/>Qwen3-4B-Instruct · llama.cpp"]
    D --> E["CosyVoice2 合成<br/>Piper 后备"]
    E --> F["客户端播放<br/>24 kHz PCM16 / WAV"]
```

## 环境要求

| 项目 | 建议 |
|---|---|
| 系统 | Windows 10/11（主要支持）；服务端的 HTTP/TCP/UDP 也可跑在 Linux/macOS |
| Python | 3.11 |
| 显卡 | NVIDIA，建议 8 GB 显存（4 GB 可换小模型，纯 CPU 也能跑但较慢） |
| 磁盘 | 全部模型约 10 GB |
| 麦克风 | 客户端按住说话需要（可选） |

## 安装

```bash
git clone https://github.com/liulei9898/EchoLearn.git
cd EchoLearn

# 1) Python 3.11 环境（conda 或 venv）
conda create -n echolearn python=3.11 -y
conda activate echolearn

# 2) 基础依赖
pip install -r requirements.txt

# 3) CUDA 版 llama.cpp（预编译 wheel，比自行编译快很多）
#    https://github.com/abetlen/llama-cpp-python/releases
pip install llama_cpp_python-0.3.37-py3-none-win_amd64.whl
```

### CosyVoice2 源码与依赖（自然女声）

```bash
git clone https://github.com/FunAudioLLM/CosyVoice.git third_party/CosyVoice-main
cd third_party/CosyVoice-main
git submodule update --init --recursive      # 拉取 Matcha-TTS
cd ../..
scripts\install_cosyvoice_deps.bat           # 安装 CUDA 版 torch 与运行依赖
```

> 只用轻量 Piper 音色可以跳过这步，直接使用 `config.8gb-lite.yaml`。

### 下载模型

| 用途 | 模型 | HuggingFace | 体积 |
|---|---|---|---|
| 对话（默认） | Qwen3-4B-Instruct-2507 · Q4_K_M | [unsloth/Qwen3-4B-Instruct-2507-GGUF](https://huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF) | 2.33 GB |
| 对话（最小） | Qwen2.5-0.5B-Instruct · Q4_K_M | [bartowski/Qwen2.5-0.5B-Instruct-GGUF](https://huggingface.co/bartowski/Qwen2.5-0.5B-Instruct-GGUF) | 0.37 GB |
| 对话 | Qwen2.5-1.5B-Instruct · Q4_K_M | [bartowski/Qwen2.5-1.5B-Instruct-GGUF](https://huggingface.co/bartowski/Qwen2.5-1.5B-Instruct-GGUF) | 0.92 GB |
| 对话 | Qwen2.5-3B-Instruct · Q4_K_M | [bartowski/Qwen2.5-3B-Instruct-GGUF](https://huggingface.co/bartowski/Qwen2.5-3B-Instruct-GGUF) | 1.80 GB |
| 对话 | Qwen2.5-7B-Instruct · Q4_K_M | [bartowski/Qwen2.5-7B-Instruct-GGUF](https://huggingface.co/bartowski/Qwen2.5-7B-Instruct-GGUF) | 4.36 GB |
| 对话 | Qwen2.5-14B-Instruct · Q4_K_M | [bartowski/Qwen2.5-14B-Instruct-GGUF](https://huggingface.co/bartowski/Qwen2.5-14B-Instruct-GGUF) | 8.37 GB |
| 对话 | Phi-3.5-mini-instruct · Q4_K_M | [bartowski/Phi-3.5-mini-instruct-GGUF](https://huggingface.co/bartowski/Phi-3.5-mini-instruct-GGUF) | 2.23 GB |
| 对话 | Llama-3.2-3B-Instruct · Q4_K_M | [bartowski/Llama-3.2-3B-Instruct-GGUF](https://huggingface.co/bartowski/Llama-3.2-3B-Instruct-GGUF) | 1.88 GB |
| 识别 | faster-whisper large-v3-turbo (CT2) | [deepdml/faster-whisper-large-v3-turbo-ct2](https://huggingface.co/deepdml/faster-whisper-large-v3-turbo-ct2) | ~1.6 GB |
| 合成（自然） | CosyVoice2-0.5B | [FunAudioLLM/CosyVoice2-0.5B](https://huggingface.co/FunAudioLLM/CosyVoice2-0.5B) · [ModelScope iic/CosyVoice2-0.5B](https://modelscope.cn/models/iic/CosyVoice2-0.5B) | ~2 GB |
| 合成（轻量） | Piper `zh_CN-huayan-medium` | [rhasspy/piper-voices](https://huggingface.co/rhasspy/piper-voices/tree/main/zh/zh_CN/huayan/medium) | 63 MB |

两种下载方式：

```bash
# A) 一条命令（优先走 hf-mirror，CosyVoice 走 ModelScope）
python scripts/download_models.py             # 全部
python scripts/download_models.py --only llm  # 只下默认大模型

# B) 手动放置到以下位置
#    models/Qwen3-4B-Instruct-2507-Q4_K_M.gguf
#    models/whisper/faster-whisper-large-v3-turbo/
#    models/CosyVoice2-0.5B/
#    models/piper/zh_CN-huayan-medium.onnx（含 .onnx.json）
```

模型文件**不随仓库分发**（见 `.gitignore`）。

## 运行

```bash
# 服务端：同时开启 HTTP + TCP + UDP（默认配置 config.8gb.yaml）
python -m server.main --config config.8gb.yaml --protocol http,tcp,udp

# Windows 也可直接双击 run_server.bat / run_client.bat
python client/client_qt.py
```

服务端界面打开后会自动拉起服务（`EchoLearnServer.exe --no-autostart` 可关闭自动启动）。首次启动要把模型载入显存，通常需要 10~60 秒。

| 配置文件 | 识别 | 合成 | 显存 | 适用场景 |
|---|---|---|---|---|
| `config.yaml` | large-v3-turbo | CosyVoice2 (fp32) | 12 GB+ | 追求最佳音质 |
| `config.8gb.yaml` | large-v3-turbo | CosyVoice2 (fp16) | 8 GB | 默认 |
| `config.8gb-lite.yaml` | large-v3-turbo | Piper | 6 GB | 启动最快、不装 CosyVoice |

### 模型加密（`.elmm`，防止拷走直接用）

把程序交给别人使用时，可以只发加密模型而不是明文 GGUF：

```bash
# 1) 客户机器上取机器码，发给你
python scripts/encrypt_model.py --show-machine

# 2) 发布方加密并绑定该机器（可选 --expires 2027-12-31 设置到期日）
python scripts/encrypt_model.py -i models/Qwen3-4B-Instruct-2507-Q4_K_M.gguf --bind <机器码>
```

- 产物：`models/xxx.elmm`（AES-256-GCM 分块加密，带完整性校验）+ `license.key`
  （`key=`，可选 `machine=`、`expires=`）。
- 把 `llm.model_path` 指向 `.elmm` 即可；服务端启动时解密到进程私有临时文件
  （4B Q4 模型约 3 秒），服务停止时自动删除。
- `license.key` 与 `EchoLearnServer.exe` 放在同一目录一起分发；缺失、机器不符或已过期都会
  拒绝加载并给出明确提示。
- 说明：纯 Python + 本地文件的加密能挡住"拷走即用"，但挡不住专业逆向；需要更强保护时用
  按机器授权（`--bind <机器码>`），或改成原生加密加载器 / 联网授权。

### 切换对话大模型

- **界面**：服务端窗口 →「模型」→「管理」→ 下载后点「使用此模型」→ 重启服务。
- **命令行**：`--model qwen2.5-3b-instruct-q4km`（清单 id，见 [`assets/models.yaml`](assets/models.yaml)）或 `--model-path D:/models/xxx.gguf`。
- 选择结果写入 `settings.json` 的 `llm_model_id` / `llm_model_path`，启动时覆盖 `llm.model_path`。

## 一分钟调通接口

完整说明（curl / Python / C# / JavaScript）：[`docs/API.md`](docs/API.md)。

```bash
# 健康检查
curl http://127.0.0.1:8000/health

# 文本对话（返回 JSON + base64 WAV）
curl -X POST http://127.0.0.1:8000/api/v1/chat/text \
     -H "Content-Type: application/json" \
     -d '{"session_id":"demo","text":"你好，介绍一下你自己","voice":"female_young"}'

# 纯语音合成导出 → tts.wav
curl -X POST "http://127.0.0.1:8000/api/v1/tts?binary=1" \
     -H "Content-Type: application/json" \
     -d '{"text":"同学们，过马路一定要走斑马线。","voice":"kid_safety"}' -o tts.wav

# 语音对话（流式帧）
curl -N -X POST "http://127.0.0.1:8000/api/v1/chat?session_id=demo&stream=1" \
     --data-binary "@question.wav" -o frames.bin
```

流式帧格式（HTTP `?stream=1` 与 TCP、UDP 一致）：`[4 字节大端 meta 长度][UTF-8 JSON meta][payload]`。

## 界面截图

| 客户端 · 浅色 | 客户端 · 深色 |
|---|---|
| ![客户端浅色](docs/images/zh-CN/client-light.png) | ![客户端深色](docs/images/zh-CN/client-dark.png) |

| 服务端 · 浅色 | 服务端 · 深色 |
|---|---|
| ![服务端浅色](docs/images/zh-CN/server-light.png) | ![服务端深色](docs/images/zh-CN/server-dark.png) |

| 模型管理 | 语音合成台 |
|---|---|
| ![模型管理](docs/images/zh-CN/server-models.png) | ![语音合成](docs/images/zh-CN/tts-light.png) |

## 打包为独立 exe

```bat
scripts\build_server_exe.bat   :: dist_server\EchoLearnServer\EchoLearnServer.exe（目录模式）
scripts\build_client_exe.bat   :: dist\EchoLearnClient.exe（单文件）
```

`models` 目录放在 `EchoLearnServer.exe` 旁边即可；`config*.yaml` 与 `assets/` 会自动复制。

## 目录结构

```
EchoLearn/
├─ server/            # 推理流水线（STT→LLM→TTS）、HTTP/TCP/UDP 服务、tkinter 界面、模型清单
├─ client/            # PyQt5 客户端 + 三种传输实现 + 帮助窗口
├─ shared/            # 多语言（8 种）、明暗皮肤、本地设置
├─ assets/            # 词条、参考人声、模型清单、图标
├─ docs/API.md        # HTTP / TCP / UDP 接口文档与示例
├─ unity/             # C# HTTP / TCP 参考客户端
├─ scripts/           # download_models.py、selftest.py、PyInstaller 打包脚本
├─ config*.yaml       # 三套服务端预设（高音质 / 8GB / 轻量）
└─ requirements.txt
```

## 致谢

- [Qwen3](https://huggingface.co/Qwen)、[Qwen2.5](https://huggingface.co/Qwen)：通义千问团队；GGUF 由 [unsloth](https://huggingface.co/unsloth)、[bartowski](https://huggingface.co/bartowski) 提供
- [faster-whisper](https://github.com/SYSTRAN/faster-whisper) 与 [CTranslate2](https://github.com/OpenNMT/CTranslate2)
- [CosyVoice](https://github.com/FunAudioLLM/CosyVoice)（FunAudioLLM）、[Matcha-TTS](https://github.com/shivammehta25/Matcha-TTS)
- [Piper](https://github.com/rhasspy/piper) 与 [rhasspy/piper-voices](https://huggingface.co/rhasspy/piper-voices)
- [llama-cpp-python](https://github.com/abetlen/llama-cpp-python)、[PyQt5](https://pypi.org/project/PyQt5/)、[sv-ttk](https://github.com/rdbende/Sun-Valley-ttk-theme)

## 许可证

[MIT](LICENSE)