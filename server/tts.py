"""离线语音合成封装（Piper）。"""
from __future__ import annotations

import io
import sys
import time
import wave
from typing import Dict, List, Optional, Tuple

import numpy as np

from .config import TTSConfig


class SpeechSynthesizer:
    def __init__(self, cfg: TTSConfig):
        from piper import PiperVoice

        self.cfg = cfg
        t0 = time.time()
        try:
            from piper import SynthesisConfig

            self.voice = PiperVoice.load(cfg.voice_model)
            self.syn_cfg = SynthesisConfig(
                length_scale=cfg.length_scale,
                noise_scale=cfg.noise_scale,
                noise_w_scale=cfg.noise_w,
            )
        except ImportError:  # 兼容旧版 piper 1.2
            self.voice = PiperVoice.load(cfg.voice_model, config_path=cfg.voice_model + ".json")
            self.syn_cfg = None
        self.load_seconds = time.time() - t0
        self.sample_rate = int(getattr(self.voice.config, "sample_rate", 22050))
        print(f"[tts] 音色 {cfg.voice_model.split('/')[-1].split(chr(92))[-1]} 加载完成 "
              f"{self.load_seconds:.1f}s (sr={self.sample_rate})", file=sys.stderr)

    # ------------------------------------------------------------------
    def voices(self) -> List[Dict[str, object]]:
        """Piper 只内置一个音色。"""
        name = self.cfg.voice_model.replace("\\", "/").split("/")[-1].split(".")[0]
        return [{"id": "default", "name": name, "default": True}]

    def synthesize_wav(self, text: str, voice: Optional[str] = None) -> Tuple[bytes, int]:
        """文本 -> 完整 WAV 文件字节 + 采样率（Piper 只有单音色，voice 忽略）。"""
        text = (text or "").strip()[: self.cfg.max_chars]
        if not text:
            return b"", self.sample_rate
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            if self.syn_cfg is not None:
                self.voice.synthesize_wav(text, wf, syn_config=self.syn_cfg)
            else:
                self.voice.synthesize_wav(text, wf)
            sr = wf.getframerate()
        return buf.getvalue(), sr

    def synthesize_pcm(self, text: str, voice: Optional[str] = None) -> Tuple[np.ndarray, int]:
        """文本 -> int16 PCM 数组 + 采样率（UDP/流式场景用）。"""
        wav, sr = self.synthesize_wav(text)
        if not wav:
            return np.zeros(0, dtype=np.int16), self.sample_rate
        with wave.open(io.BytesIO(wav), "rb") as wf:
            pcm = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16)
        return pcm, sr

    def info(self) -> Dict[str, object]:
        return {
            "voice": self.cfg.voice_model.split("\\")[-1].split("/")[-1],
            "sample_rate": self.sample_rate,
        }