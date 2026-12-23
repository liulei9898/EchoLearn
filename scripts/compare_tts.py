"""同一句话分别用 Piper 与 CosyVoice2 合成，对比音质与噪声指标。

用法：python scripts/compare_tts.py [--text "要合成的话"]
输出：.tts_test/piper.wav、.tts_test/cosyvoice2.wav 及频谱统计
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import soundfile as sf

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
OUT = ROOT / ".tts_test"


def metrics(path: Path) -> str:
    data, sr = sf.read(str(path), dtype="float32", always_2d=True)
    mono = data.mean(axis=1)
    spec = np.abs(np.fft.rfft(mono))
    freqs = np.fft.rfftfreq(len(mono), 1 / sr)
    total = spec.sum() + 1e-9
    bands = []
    for lo, hi in ((0, 4000), (4000, 8000), (8000, sr / 2)):
        m = (freqs >= lo) & (freqs < hi)
        bands.append(f"{lo}-{int(hi)}Hz {spec[m].sum() / total * 100:.2f}%")
    clip = int(np.sum(np.abs(mono) > 0.999))
    return (
        f"时长 {len(mono)/sr:.2f}s  峰值 {np.abs(mono).max():.3f}  削波样本 {clip}  | "
        + "  ".join(bands)
    )


def synth_piper(text: str) -> Path:
    from server.config import load_config
    from server.tts import SpeechSynthesizer

    cfg = load_config()
    tts = SpeechSynthesizer(cfg.tts)
    wav, _sr = tts.synthesize_wav(text)
    path = OUT / "piper.wav"
    path.write_bytes(wav)
    return path


def synth_cosyvoice(text: str) -> Path:
    from server.config import load_config
    from server.tts_cosyvoice import CosyVoiceSynthesizer

    cfg = load_config()
    tts = CosyVoiceSynthesizer(cfg.tts)
    wav, _sr = tts.synthesize_wav(text)
    path = OUT / "cosyvoice2.wav"
    path.write_bytes(wav)
    return path


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--text", default="你好，我是你的语音助手，很高兴为你服务。")
    args = ap.parse_args()
    OUT.mkdir(exist_ok=True)

    for name, fn in (("Piper", synth_piper), ("CosyVoice2", synth_cosyvoice)):
        try:
            path = fn(args.text)
            print(f"[{name}] {path.relative_to(ROOT)}")
            print(f"          {metrics(path)}")
        except Exception as exc:
            print(f"[{name}] 失败：{exc}")


if __name__ == "__main__":
    main()