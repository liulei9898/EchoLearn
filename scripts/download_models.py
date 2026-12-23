"""下载全部离线模型到 models/ 目录（走 hf-mirror 镜像）。

包含：
  1. Qwen3-4B-Instruct-2507 Q4_K_M GGUF  （对话大模型）
  2. Piper zh_CN-huayan-medium            （离线语音合成）
  3. faster-whisper large-v3-turbo        （语音识别）

用法：  python scripts/download_models.py [--only llm|tts|stt]
"""
import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODELS = ROOT / "models"

# 国内网络无法直连 huggingface.co，统一走镜像
os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
os.environ.setdefault("HF_HUB_ENABLE_HF_TRANSFER", "0")

from huggingface_hub import hf_hub_download, snapshot_download  # noqa: E402

GGUF_REPO = "unsloth/Qwen3-4B-Instruct-2507-GGUF"
GGUF_FILE = "Qwen3-4B-Instruct-2507-Q4_K_M.gguf"

PIPER_REPO = "rhasspy/piper-voices"
PIPER_FILES = [
    "zh/zh_CN/huayan/medium/zh_CN-huayan-medium.onnx",
    "zh/zh_CN/huayan/medium/zh_CN-huayan-medium.onnx.json",
]

WHISPER_REPO = "deepdml/faster-whisper-large-v3-turbo-ct2"

COSYVOICE_MODEL = "iic/CosyVoice2-0.5B"


def download_cosyvoice() -> None:
    """CosyVoice2 权重走 ModelScope（国内直连），约 2GB。"""
    dest = MODELS / "CosyVoice2-0.5B"
    if dest.exists() and (dest / "cosyvoice2.yaml").exists():
        print(f"[cosy] 已存在，跳过 {dest}")
        return
    from modelscope import snapshot_download

    print(f"[cosy] 下载 {COSYVOICE_MODEL} ...")
    snapshot_download(COSYVOICE_MODEL, local_dir=str(dest))
    print(f"[cosy] 完成 -> {dest}")


def download_llm() -> None:
    dest = MODELS / GGUF_FILE
    if dest.exists() and dest.stat().st_size > 2 * 1024 ** 3:
        print(f"[llm] 已存在，跳过 {dest}")
        return
    MODELS.mkdir(parents=True, exist_ok=True)
    print(f"[llm] 下载 {GGUF_REPO}/{GGUF_FILE} ...")
    hf_hub_download(
        repo_id=GGUF_REPO,
        filename=GGUF_FILE,
        local_dir=str(MODELS),
        endpoint=os.environ["HF_ENDPOINT"],
    )
    print(f"[llm] 完成 -> {dest}")


def download_tts() -> None:
    out = MODELS / "piper"
    out.mkdir(parents=True, exist_ok=True)
    for f in PIPER_FILES:
        target = out / Path(f).name
        if target.exists():
            print(f"[tts] 已存在，跳过 {target}")
            continue
        print(f"[tts] 下载 {f} ...")
        hf_hub_download(
            repo_id=PIPER_REPO,
            filename=f,
            local_dir=str(out),
            endpoint=os.environ["HF_ENDPOINT"],
        )
    print(f"[tts] 完成 -> {out}")


def download_stt() -> None:
    dest = MODELS / "whisper" / "faster-whisper-large-v3-turbo"
    if dest.exists() and any(dest.iterdir()):
        print(f"[stt] 已存在，跳过 {dest}")
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    print(f"[stt] 下载 {WHISPER_REPO} ...")
    snapshot_download(
        repo_id=WHISPER_REPO,
        local_dir=str(dest),
        endpoint=os.environ["HF_ENDPOINT"],
    )
    print(f"[stt] 完成 -> {dest}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", choices=["llm", "tts", "stt", "cosy"], help="只下载指定部分")
    args = ap.parse_args()
    tasks = {"llm": download_llm, "tts": download_tts, "stt": download_stt, "cosy": download_cosyvoice}
    if args.only:
        tasks[args.only]()
        return
    for name in ("llm", "tts", "cosy", "stt"):
        try:
            tasks[name]()
        except Exception as exc:  # 单项失败不影响其它模型
            print(f"[{name}] 下载失败: {exc}", file=sys.stderr)


if __name__ == "__main__":
    main()