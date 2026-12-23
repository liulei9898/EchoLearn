"""语音识别封装（faster-whisper / CTranslate2，GPU 优先）。"""
from __future__ import annotations

import sys
import time
from pathlib import Path
from typing import Dict, Optional

import numpy as np

from .config import STTConfig

SAMPLE_RATE = 16000


class SpeechRecognizer:
    def __init__(self, cfg: STTConfig):
        from faster_whisper import WhisperModel

        self.cfg = cfg
        device, compute_type = self._resolve_device(cfg)
        self.device, self.compute_type = device, compute_type

        # 优先使用本地已下载模型目录，找不到时按模型名在线拉取
        local_dir = Path(cfg.download_root) / f"faster-whisper-{cfg.model}"
        model_ref = str(local_dir) if local_dir.exists() else cfg.model

        t0 = time.time()
        self.model = WhisperModel(
            model_ref,
            device=device,
            compute_type=compute_type,
            download_root=cfg.download_root,
        )
        self.load_seconds = time.time() - t0
        print(
            f"[stt] 模型 {cfg.model} 加载完成 {self.load_seconds:.1f}s "
            f"(device={device}, compute={compute_type})",
            file=sys.stderr,
        )

    @staticmethod
    def _resolve_device(cfg: STTConfig) -> tuple[str, str]:
        device = cfg.device
        if device == "auto":
            try:
                import ctranslate2

                device = "cuda" if ctranslate2.get_cuda_device_count() > 0 else "cpu"
            except Exception:
                device = "cpu"
        compute = cfg.compute_type
        if compute == "auto":
            compute = "float16" if device == "cuda" else "int8"
        return device, compute

    def transcribe(self, audio: np.ndarray) -> str:
        """audio: 16kHz 单声道 float32。"""
        if audio.size < SAMPLE_RATE * 0.15:  # 少于 0.15s 视为噪声
            return ""
        segments, _info = self.model.transcribe(
            audio,
            language=self.cfg.language or None,
            beam_size=self.cfg.beam_size,
            vad_filter=self.cfg.vad_filter,
            vad_parameters={"min_silence_duration_ms": 400} if self.cfg.vad_filter else None,
            condition_on_previous_text=False,
            without_timestamps=True,
        )
        return "".join(seg.text for seg in segments).strip()

    def warmup(self) -> None:
        """预热一次推理，避免首个请求因 CUDA 内核/PTX JIT 编译而超时。"""
        noise = (np.random.randn(SAMPLE_RATE).astype(np.float32) * 0.01)
        segments, _ = self.model.transcribe(
            noise, language=self.cfg.language or None, vad_filter=False, without_timestamps=True
        )
        for _ in segments:
            pass

    def info(self) -> Dict[str, object]:
        return {
            "model": self.cfg.model,
            "device": self.device,
            "compute_type": self.compute_type,
            "language": self.cfg.language or "auto",
        }