"""敏感词过滤：用户输入 + 模型回复双向过滤。

配置见 assets/sensitive_words.yaml：
- mode: mask   命中词替换为 replacement（默认 *），对话继续；
- mode: refuse 用户输入命中时直接返回 refuse_reply，不调用大模型。

匹配规则：忽略大小写、空白与标点（"敏 感"、"傻*逼" 这类简单绕过也能命中），
所以英文词是子串匹配（porn 会命中 pornography）。
"""
from __future__ import annotations

import re
import unicodedata
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import yaml

from .config import ROOT


def _norm(text: str) -> str:
    return "".join(unicodedata.normalize("NFKC", text).lower().split())


def _pattern(word: str) -> "re.Pattern[str]":
    """词内每个字符之间允许任意空白/标点，兼容"傻 逼"、"f.u.c.k" 之类变体。"""
    chars = [re.escape(c) for c in unicodedata.normalize("NFKC", word).lower() if not c.isspace()]
    return re.compile(r"[\W_]*".join(chars), re.IGNORECASE)


class SensitiveFilter:
    """双向敏感词过滤器（输入命中可屏蔽/拒绝，输出命中替换或改成固定话术）。"""

    enabled: bool = False
    mode: str = "mask"
    replacement: str = "*"
    refuse_reply: str = "这个问题我不方便回答，我们换一个话题吧。"
    scan: set = {"user", "reply"}
    words: List[str] = []
    patterns: List[Tuple[str, "re.Pattern[str]"]] = []

    def __init__(self, path: Optional[Path] = None) -> None:
        cfg_path = Path(path) if path else Path(ROOT) / "assets" / "sensitive_words.yaml"
        self.enabled = False
        self.mode = "mask"
        self.replacement = "*"
        self.refuse_reply = "这个问题我不方便回答，我们换一个话题吧。"
        self.scan = {"user", "reply"}
        self.words = []
        self.patterns = []
        try:
            data = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
        except FileNotFoundError:
            return
        except Exception as exc:
            print(f"[sensitive] 读取 {cfg_path.name} 失败：{exc}", flush=True)
            return
        self.enabled = bool(data.get("enabled", True))
        self.mode = str(data.get("mode") or "mask").strip().lower()
        self.replacement = str(data.get("replacement") or "*")
        self.refuse_reply = str(data.get("refuse_reply") or self.refuse_reply)
        self.scan = {str(x).lower() for x in (data.get("scan") or ["user", "reply"])}
        for word in data.get("words") or []:
            word = str(word).strip()
            if word:
                self.words.append(word)
                self.patterns.append((word, _pattern(word)))

    # ------------------------------------------------------------------
    def check(self, text: str, source: str = "user") -> Tuple[str, List[str], bool]:
        """返回 (处理后的文本, 命中词列表, 是否应拒绝)。"""
        if not text or not self.enabled or source not in self.scan or not self.patterns:
            return text, [], False
        hits = [word for word, pat in self.patterns if pat.search(text)]
        if not hits:
            return text, [], False
        if self.mode == "refuse":
            return text, hits, True
        cleaned = text
        for _word, pat in self.patterns:
            cleaned = pat.sub(self.replacement, cleaned)
        return cleaned, hits, False

    def stats(self) -> Dict[str, object]:
        return {"enabled": self.enabled, "mode": self.mode,
                "count": len(self.words), "scan": sorted(self.scan)}