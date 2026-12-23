"""人声清单：读取 assets/voices/voices.yaml，得到可用的零样本参考音色。"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import List

import yaml

from .config import TTSConfig


@dataclass
class Voice:
    id: str
    name: str
    wav: str
    text: str

    def as_dict(self) -> dict:
        return {"id": self.id, "name": self.name}


def load_voices(cfg: TTSConfig) -> List[Voice]:
    """读清单；清单缺失或为空时退化成 prompt_wav / prompt_text 这一条音色。"""
    path = Path(cfg.voices_file)
    items: List[Voice] = []
    if path.exists():
        try:
            raw = yaml.safe_load(path.read_text(encoding="utf-8")) or []
        except Exception:
            raw = []
        base = path.parent
        for item in raw:
            if not isinstance(item, dict) or not item.get("wav"):
                continue
            wav = Path(str(item["wav"]))
            if not wav.is_absolute():
                wav = base / wav
            if not wav.exists():
                continue
            text = str(item.get("text") or "").strip()
            txt = wav.with_suffix(".txt")
            if not text and txt.exists():
                text = txt.read_text(encoding="utf-8").strip()
            items.append(Voice(
                id=str(item.get("id") or wav.stem),
                name=str(item.get("name") or wav.stem),
                wav=str(wav),
                text=text,
            ))
    if not items:
        items.append(Voice("default", "默认人声", cfg.prompt_wav, cfg.prompt_text))
    return items