"""CosyVoice2-0.5B 离线语音合成（预置女声，自然读音）。

依赖 third_party/CosyVoice-main 仓库代码与 models/CosyVoice2-0.5B 权重；
对外接口与 piper 版 SpeechSynthesizer 一致：synthesize_wav / sample_rate / info。
"""
from __future__ import annotations

import io
import sys
import time
import wave
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np

from .config import TTSConfig


def _shape_pauses(audio: np.ndarray, sample_rate: int,
                  thresh_ratio: float = 0.02, max_pause: float = 0.32,
                  keep_pause: float = 0.18) -> np.ndarray:
    """去掉首尾静音，并把超过 max_pause 的中间停顿压到 keep_pause。

    CosyVoice 指令模式（活泼语气）容易插入很长的停顿，听起来拖沓，
    这里做一次轻量整形，让语音节奏接近真人对话。
    """
    if audio.size == 0:
        return audio
    frame = max(1, int(0.02 * sample_rate))
    n = audio.size // frame
    if n < 5:
        return audio
    energy = np.sqrt(np.mean(audio[: n * frame].reshape(n, frame) ** 2, axis=1))
    peak = float(energy.max()) or 1.0
    voiced = energy > peak * thresh_ratio
    if not voiced.any():
        return audio

    # 1) 找连续段（有声/静音）
    segs = []
    i = 0
    while i < n:
        j = i
        while j < n and voiced[j] == voiced[i]:
            j += 1
        segs.append((i, j, bool(voiced[i])))
        i = j
    # 2) 去掉首尾静音
    while segs and not segs[0][2]:
        segs.pop(0)
    while segs and not segs[-1][2]:
        segs.pop()
    if not segs:
        return audio
    # 3) 压缩过长停顿
    cap = int(max_pause / 0.02)
    keep = int(keep_pause / 0.02)
    out = []
    for s, e, is_voice in segs:
        length = e - s
        if not is_voice and length > cap:
            length = keep
        out.append(audio[s * frame: (s + length) * frame])
    return np.concatenate(out) if out else audio


def _patch_frozen_inspect() -> None:
    """打包后（frozen）模块源码不可读，transformers 的文档装饰器会调用
    inspect.getsource 抛 OSError('could not get source code')，这里直接短路。"""
    try:
        from transformers.utils import doc as tdoc

        tdoc.get_docstring_indentation_level = lambda _func: 8
    except Exception:
        pass


def _disable_typeguard() -> None:
    """打包后 typeguard 读不到待检查函数的源码（PYZ 内没有 .py），
    会让 inflect 等依赖它的库在导入阶段直接报错，这里关闭运行时类型检查。"""

    def _identity(func=None, **_kwargs):
        if callable(func):
            return func
        return lambda f: f

    try:
        import typeguard
        import typeguard._decorators as _decorators
    except Exception:
        return
    typeguard.typechecked = _identity
    _decorators.typechecked = _identity


class _SourcePackageFinder:
    """打包后优先从 exe 附带的源码目录导入 cosyvoice/matcha。

    PYZ 里的模块没有可读源码，inspect.getsource / torch.jit 会报
    "could not get source code"，因此这两个包必须走磁盘上的 .py。
    """

    def __init__(self, base: Path, names: Tuple[str, ...]):
        self.base = base
        self.names = names

    def find_spec(self, fullname, path=None, target=None):  # noqa: ANN001
        if fullname.split(".")[0] not in self.names:
            return None
        import importlib.machinery as machinery

        return machinery.PathFinder.find_spec(fullname, path or [str(self.base)], target)


def _install_source_finder() -> None:
    base = Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
    names = ("cosyvoice", "matcha")
    if not all((base / n / "__init__.py").exists() for n in names):
        return
    for finder in sys.meta_path:
        if getattr(finder, "_qwen_source_finder", False):
            return
    finder = _SourcePackageFinder(base, names)
    finder._qwen_source_finder = True
    sys.meta_path.insert(0, finder)
    if str(base) not in sys.path:
        sys.path.insert(0, str(base))


class CosyVoiceSynthesizer:
    def __init__(self, cfg: TTSConfig):
        repo = Path(cfg.cosyvoice_dir)
        model_dir = Path(cfg.cosyvoice_model)
        if not model_dir.exists():
            raise FileNotFoundError(f"缺少 CosyVoice2 权重目录: {model_dir}")
        if not getattr(sys, "frozen", False):
            # 源码运行：仓库要求把自身与 Matcha-TTS 加入 sys.path；打包后代码已内置
            if not (repo / "cosyvoice").exists():
                raise FileNotFoundError(f"缺少 CosyVoice 代码目录: {repo}")
            for p in (repo / "third_party" / "Matcha-TTS", repo):
                sp = str(p)
                if sp not in sys.path:
                    sys.path.insert(0, sp)
        else:
            _patch_frozen_inspect()
            _install_source_finder()
            _disable_typeguard()

        from cosyvoice.cli.cosyvoice import CosyVoice2

        from .voices import load_voices

        self.cfg = cfg
        t0 = time.time()
        self.model = CosyVoice2(
            str(model_dir), load_jit=False, load_trt=False, load_vllm=False, fp16=cfg.fp16
        )
        self.sample_rate = int(self.model.sample_rate)
        # 预提取每个人声的参考特征并缓存，避免每次请求重复提取
        self._voice_defs = load_voices(cfg)
        self._spk_ids: Dict[str, str] = {}
        self._wavs: Dict[str, str] = {}
        for v in self._voice_defs:
            try:
                self.model.add_zero_shot_spk(v.text, v.wav, v.id)
            except Exception as exc:
                print(f"[tts] 人声 {v.id} 加载失败: {exc}", file=sys.stderr)
                continue
            self._spk_ids[v.id] = v.id
            self._wavs[v.id] = v.wav
        if not self._spk_ids:
            raise RuntimeError("没有任何可用人声，请检查 assets/voices/voices.yaml")
        self.default_voice = cfg.voice if cfg.voice in self._spk_ids else next(iter(self._spk_ids))
        self.load_seconds = time.time() - t0
        print(
            f"[tts] CosyVoice2 加载完成 {self.load_seconds:.1f}s "
            f"(人声={','.join(self._spk_ids)} 默认={self.default_voice} "
            f"sr={self.sample_rate}, fp16={cfg.fp16})",
            file=sys.stderr,
        )

    # ------------------------------------------------------------------
    def voices(self) -> List[Dict[str, object]]:
        return [
            {"id": v.id, "name": v.name, "default": v.id == self.default_voice}
            for v in self._voice_defs if v.id in self._spk_ids
        ]

    def _resolve(self, voice: Optional[str]) -> str:
        return voice if voice in self._spk_ids else self.default_voice

    def _infer(self, text: str, instruct: str, spk: str) -> np.ndarray:
        if instruct:
            # 指令模式：用自然语言控制语气（更活泼、带情绪，避免念稿感）
            outs = self.model.inference_instruct2(
                text, instruct, self._wavs[spk], spk, stream=False, speed=self.cfg.speed
            )
        else:
            outs = self.model.inference_zero_shot(
                text, "", "", spk, stream=False, speed=self.cfg.speed
            )
        pieces = [out["tts_speech"].reshape(-1).float().cpu().numpy() for out in outs]
        return np.concatenate(pieces) if pieces else np.zeros(0, dtype=np.float32)

    def synthesize_pcm(self, text: str, voice: Optional[str] = None) -> Tuple[np.ndarray, int]:
        """文本 -> int16 PCM 数组 + 采样率（流式分段合成用）。"""
        text = (text or "").strip()[: self.cfg.max_chars]
        if not text:
            return np.zeros(0, dtype=np.int16), self.sample_rate
        instruct = (getattr(self.cfg, "instruct", "") or "").strip()
        spk = self._resolve(voice)

        audio = self._infer(text, instruct, spk)
        # 指令模式偶发“拖长腔”（同样一句被拉成 2~3 倍时长），超出合理范围就重合成一次
        expected = max(1.0, len(text) / 5.0 / max(self.cfg.speed, 0.5))
        dur = audio.size / self.sample_rate
        if dur > expected * 1.8:
            alt = self._infer(text, instruct, spk)
            if alt.size and alt.size < audio.size:
                audio = alt
        audio = _shape_pauses(audio, self.sample_rate)
        # 峰值归一到 -1.5dBFS，避免削波造成"电流声"式失真
        peak = float(np.abs(audio).max()) if audio.size else 0.0
        if peak > 0:
            audio = audio * (0.84 / max(peak, 0.84))
        return (np.clip(audio, -1.0, 1.0) * 32767.0).astype("<i2"), self.sample_rate

    def synthesize_wav(self, text: str, voice: Optional[str] = None) -> Tuple[bytes, int]:
        pcm, sr = self.synthesize_pcm(text, voice)
        if pcm.size == 0:
            return b"", sr
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sr)
            wf.writeframes(pcm.tobytes())
        return buf.getvalue(), sr

    def info(self) -> Dict[str, object]:
        return {
            "engine": "cosyvoice2",
            "voice": self.default_voice,
            "voices": len(self._spk_ids),
            "sample_rate": self.sample_rate,
        }