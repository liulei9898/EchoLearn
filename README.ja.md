# EchoLearn（エコー学堂）

**完全オフラインの音声対話 — 音声認識 → ローカル LLM → 音声合成。クラウドも API キーも不要。**

[简体中文](README.zh-CN.md) · [繁體中文](README.zh-TW.md) · [English](README.md) · **日本語** · [한국어](README.ko.md) · [Español](README.es.md) · [Français](README.fr.md) · [Deutsch](README.de.md)

![EchoLearn デスクトップクライアント](docs/images/ja/client-light.png)

EchoLearn は 1 台の Windows PC で完結するデスクトップ音声アシスタントです。**PyQt5 クライアント**、**tkinter サーバー画面**、**FastAPI HTTP サービス**に加え、Unity などから使える **TCP / UDP** を提供します。認識・対話・合成はすべてローカルで実行され、音声が外部へ送信されることはありません。

---

## 特長

- **完全オフライン**：faster-whisper で認識 → llama.cpp で GGUF モデル → CosyVoice2 のゼロショット合成（Piper は軽量フォールバック）。
- **3 プロトコル共通エンジン**：HTTP `8000`、TCP `8001`、UDP `8002`。フレーム形式も処理順も同一。
- **文単位ストリーミング**：`transcript → reply → (sentence + audio)* → end`。字幕と音声が同時に届きます。
- **TTS 単体エクスポート**：`POST /api/v1/tts?binary=1` で LLM を通さず WAV を取得。
- **6 種類のゼロショット音声**：`assets/voices/voices.yaml` に 5〜20 秒の参照音声を追加するだけで声を増やせます。
- **ライト / ダークテーマ**（サーバー・クライアント両方）、UI は **8 言語**（zh-CN、zh-TW、en、ja、ko、es、fr、de）。
- **モデル管理**：推奨 GGUF 一覧、ミラー優先のダウンロード、レジューム、ワンクリック切り替え。
- **クライアントからモデル切替**：接続後、クライアントのドロップダウンで対話モデルと音声モデル（CosyVoice2 / Piper）を切り替えて聴き比べできます。
- **サーバー機能**：テキスト/音声セルフテスト、リアルタイムログ、タスクトレイ格納、画面起動時の自動サービス開始、前回設定の記憶。
- **Unity 対応**：`unity/` に C# の HTTP / TCP 参考クライアント。

## 仕組み

```mermaid
flowchart LR
    A["マイク / WAV<br/>16 kHz モノラル PCM16"] --> B["HTTP / TCP / UDP"]
    B --> C["faster-whisper<br/>音声認識"]
    C --> D["GGUF LLM<br/>Qwen3-4B-Instruct · llama.cpp"]
    D --> E["CosyVoice2 合成<br/>Piper フォールバック"]
    E --> F["クライアント再生<br/>24 kHz PCM16 / WAV"]
```

## 動作環境

| 項目 | 推奨 |
|---|---|
| OS | Windows 10/11（メイン）。HTTP/TCP/UDP サーバーは Linux/macOS でも動作 |
| Python | 3.11 |
| GPU | NVIDIA、VRAM 8 GB 推奨（4 GB なら小型モデル、CPU のみも可だが低速） |
| ディスク | 全モデルで約 10 GB |
| マイク | クライアントの押して話す機能に必要（任意） |

## インストール

```bash
git clone https://github.com/liulei9898/EchoLearn.git
cd EchoLearn

# 1) Python 3.11 環境（conda または venv）
conda create -n echolearn python=3.11 -y
conda activate echolearn

# 2) 基本依存関係
pip install -r requirements.txt

# 3) CUDA 版 llama.cpp（ビルド済み wheel を推奨）
#    https://github.com/abetlen/llama-cpp-python/releases
pip install llama_cpp_python-0.3.37-py3-none-win_amd64.whl
```

### CosyVoice2 のソースと依存関係（自然な女声）

```bash
git clone https://github.com/FunAudioLLM/CosyVoice.git third_party/CosyVoice-main
cd third_party/CosyVoice-main
git submodule update --init --recursive      # Matcha-TTS を取得
cd ../..
scripts\install_cosyvoice_deps.bat           # CUDA 版 torch と実行依存を導入
```

> 軽量な Piper のみでよければこの手順は不要です（`config.8gb-lite.yaml` を使用）。

### モデルのダウンロード

| 用途 | モデル | HuggingFace | サイズ |
|---|---|---|---|
| 対話（既定） | Qwen3-4B-Instruct-2507 · Q4_K_M | [unsloth/Qwen3-4B-Instruct-2507-GGUF](https://huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF) | 2.33 GB |
| 対話（最小） | Qwen2.5-0.5B-Instruct · Q4_K_M | [bartowski/Qwen2.5-0.5B-Instruct-GGUF](https://huggingface.co/bartowski/Qwen2.5-0.5B-Instruct-GGUF) | 0.37 GB |
| 対話 | Qwen2.5-1.5B-Instruct · Q4_K_M | [bartowski/Qwen2.5-1.5B-Instruct-GGUF](https://huggingface.co/bartowski/Qwen2.5-1.5B-Instruct-GGUF) | 0.92 GB |
| 対話 | Qwen2.5-3B-Instruct · Q4_K_M | [bartowski/Qwen2.5-3B-Instruct-GGUF](https://huggingface.co/bartowski/Qwen2.5-3B-Instruct-GGUF) | 1.80 GB |
| 対話 | Qwen2.5-7B-Instruct · Q4_K_M | [bartowski/Qwen2.5-7B-Instruct-GGUF](https://huggingface.co/bartowski/Qwen2.5-7B-Instruct-GGUF) | 4.36 GB |
| 対話 | Qwen2.5-14B-Instruct · Q4_K_M | [bartowski/Qwen2.5-14B-Instruct-GGUF](https://huggingface.co/bartowski/Qwen2.5-14B-Instruct-GGUF) | 8.37 GB |
| 対話 | Phi-3.5-mini-instruct · Q4_K_M | [bartowski/Phi-3.5-mini-instruct-GGUF](https://huggingface.co/bartowski/Phi-3.5-mini-instruct-GGUF) | 2.23 GB |
| 対話 | Llama-3.2-3B-Instruct · Q4_K_M | [bartowski/Llama-3.2-3B-Instruct-GGUF](https://huggingface.co/bartowski/Llama-3.2-3B-Instruct-GGUF) | 1.88 GB |
| 認識 | faster-whisper large-v3-turbo (CT2) | [deepdml/faster-whisper-large-v3-turbo-ct2](https://huggingface.co/deepdml/faster-whisper-large-v3-turbo-ct2) | 約 1.6 GB |
| 合成（自然） | CosyVoice2-0.5B | [FunAudioLLM/CosyVoice2-0.5B](https://huggingface.co/FunAudioLLM/CosyVoice2-0.5B) · [ModelScope iic/CosyVoice2-0.5B](https://modelscope.cn/models/iic/CosyVoice2-0.5B) | 約 2 GB |
| 合成（軽量） | Piper `zh_CN-huayan-medium` | [rhasspy/piper-voices](https://huggingface.co/rhasspy/piper-voices/tree/main/zh/zh_CN/huayan/medium) | 63 MB |

ダウンロード方法は 2 通り：

```bash
# A) コマンド 1 つ（hf-mirror 優先、CosyVoice は ModelScope）
python scripts/download_models.py             # すべて
python scripts/download_models.py --only llm  # 既定の LLM のみ

# B) 手動配置
#    models/Qwen3-4B-Instruct-2507-Q4_K_M.gguf
#    models/whisper/faster-whisper-large-v3-turbo/
#    models/CosyVoice2-0.5B/
#    models/piper/zh_CN-huayan-medium.onnx（＋ .onnx.json）
```

モデルファイルは**リポジトリに含まれません**（`.gitignore` 参照）。

## 実行

```bash
# サーバー：HTTP + TCP + UDP を同時起動（既定は config.8gb.yaml）
python -m server.main --config config.8gb.yaml --protocol http,tcp,udp

# Windows なら run_server.bat / run_client.bat をダブルクリックでも可
python client/client_qt.py
```

サーバー画面を開くとサービスが自動起動します（`--no-autostart` で無効化）。初回はモデルを VRAM に読み込むため 10〜60 秒かかります。

| 設定ファイル | 認識 | 合成 | VRAM | 用途 |
|---|---|---|---|---|
| `config.yaml` | large-v3-turbo | CosyVoice2 (fp32) | 12 GB+ | 最高音質 |
| `config.8gb.yaml` | large-v3-turbo | CosyVoice2 (fp16) | 8 GB | 既定 |
| `config.8gb-lite.yaml` | large-v3-turbo | Piper | 6 GB | 起動最速・CosyVoice 不要 |

### 対話モデルの切り替え

- **GUI**：サーバー画面 →「モデル」→「管理」→ ダウンロード →「このモデルを使う」→ サービス再起動。
- **CLI**：`--model qwen2.5-3b-instruct-q4km`（[`assets/models.yaml`](assets/models.yaml) の id）または `--model-path D:/models/xxx.gguf`。
- 選択内容は `settings.json` の `llm_model_id` / `llm_model_path` に保存され、起動時に `llm.model_path` を上書きします。

## 1 分でわかる API

詳細（curl / Python / C# / JavaScript）は [`docs/API.md`](docs/API.md)。

```bash
# ヘルスチェック
curl http://127.0.0.1:8000/health

# テキスト対話（JSON + base64 WAV）
curl -X POST http://127.0.0.1:8000/api/v1/chat/text \
     -H "Content-Type: application/json" \
     -d '{"session_id":"demo","text":"こんにちは、自己紹介して","voice":"female_young"}'

# 音声合成のみ → tts.wav
curl -X POST "http://127.0.0.1:8000/api/v1/tts?binary=1" \
     -H "Content-Type: application/json" \
     -d '{"text":"こんにちは、今日はいい天気ですね。","voice":"male_calm"}' -o tts.wav

# 音声対話（ストリーミングフレーム）
curl -N -X POST "http://127.0.0.1:8000/api/v1/chat?session_id=demo&stream=1" \
     --data-binary "@question.wav" -o frames.bin
```

ストリーミングフレーム（HTTP `?stream=1`、TCP、UDP 共通）：`[4 バイト BE の meta 長][UTF-8 JSON meta][payload]`。

## スクリーンショット

| クライアント・ライト | クライアント・ダーク |
|---|---|
| ![client light](docs/images/ja/client-light.png) | ![client dark](docs/images/ja/client-dark.png) |

| サーバー・ライト | サーバー・ダーク |
|---|---|
| ![server light](docs/images/ja/server-light.png) | ![server dark](docs/images/ja/server-dark.png) |

| モデル管理 | 音声合成 |
|---|---|
| ![model manager](docs/images/ja/server-models.png) | ![tts](docs/images/ja/tts-light.png) |

## 単体 exe のビルド

```bat
scripts\build_server_exe.bat   :: dist_server\EchoLearnServer\EchoLearnServer.exe（フォルダ形式）
scripts\build_client_exe.bat   :: dist\EchoLearnClient.exe（単一ファイル）
```

`models` フォルダを `EchoLearnServer.exe` の隣に置いてください（`config*.yaml` と `assets/` は自動コピー）。

## ディレクトリ構成

```
EchoLearn/
├─ server/            # 推論パイプライン（STT→LLM→TTS）、HTTP/TCP/UDP、tkinter 画面、モデル管理
├─ client/            # PyQt5 クライアント + 3 種の転送 + ヘルプ画面
├─ shared/            # 多言語（8 言語）、テーマ、ローカル設定
├─ assets/            # 文言、参照音声、モデル一覧、アイコン
├─ docs/API.md        # HTTP / TCP / UDP リファレンスとサンプル
├─ unity/             # C# の HTTP / TCP 参考クライアント
├─ scripts/           # download_models.py、selftest.py、PyInstaller スクリプト
├─ config*.yaml       # サーバープリセット（高音質 / 8GB / 軽量）
└─ requirements.txt
```

## 謝辞

- [Qwen3](https://huggingface.co/Qwen) / [Qwen2.5](https://huggingface.co/Qwen)（Qwen チーム）、GGUF 版は [unsloth](https://huggingface.co/unsloth) と [bartowski](https://huggingface.co/bartowski)
- [faster-whisper](https://github.com/SYSTRAN/faster-whisper) と [CTranslate2](https://github.com/OpenNMT/CTranslate2)
- [CosyVoice](https://github.com/FunAudioLLM/CosyVoice)（FunAudioLLM）、[Matcha-TTS](https://github.com/shivammehta25/Matcha-TTS)
- [Piper](https://github.com/rhasspy/piper) と [rhasspy/piper-voices](https://huggingface.co/rhasspy/piper-voices)
- [llama-cpp-python](https://github.com/abetlen/llama-cpp-python)、[PyQt5](https://pypi.org/project/PyQt5/)、[sv-ttk](https://github.com/rdbende/Sun-Valley-ttk-theme)

## ライセンス

[MIT](LICENSE)