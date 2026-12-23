"""语音关键词匹配：把识别文本里的指令词挑出来，回给客户端/Unity 驱动动画。

配置见 assets/keywords.yaml；匹配是"归一化后的子串匹配"（忽略大小写、空格、全半角），
同一关键词只返回第一次命中，按配置顺序输出，方便游戏侧按优先级处理。
"""
from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

import yaml

from .config import ROOT


def _norm(text: str) -> str:
    """NFKC 归一（全角转半角）+ 小写 + 去掉所有空白，方便中英混排匹配。"""
    return "".join(unicodedata.normalize("NFKC", text).lower().split())


@dataclass
class Keyword:
    id: str
    name: str
    action: str
    aliases: List[str]          # 已归一化
    raw_aliases: List[str]


class KeywordMatcher:
    def __init__(self, path: Optional[Path] = None) -> None:
        self.enabled = False
        self.scan = {"user"}
        self.keywords: List[Keyword] = []
        cfg_path = Path(path) if path else Path(ROOT) / "assets" / "keywords.yaml"
        try:
            data = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
        except FileNotFoundError:
            return
        except Exception as exc:  # 配置写错不影响主流程
            print(f"[keywords] 读取 {cfg_path.name} 失败：{exc}", flush=True)
            return
        self.enabled = bool(data.get("enabled", True))
        self.scan = {str(x).lower() for x in (data.get("scan") or ["user"])}
        for item in data.get("keywords") or []:
            aliases = [str(a) for a in (item.get("aliases") or []) if str(a).strip()]
            if not aliases:
                continue
            kid = str(item.get("id") or "").strip()
            if not kid:
                continue
            self.keywords.append(Keyword(
                id=kid,
                name=str(item.get("name") or kid),
                action=str(item.get("action") or kid),
                aliases=[_norm(a) for a in aliases],
                raw_aliases=aliases,
            ))

    def match(self, text: str, source: str = "user") -> List[Dict[str, object]]:
        """返回命中列表：[{id, action, name, word, source, start, end}]。"""
        if not self.enabled or source not in self.scan or not text:
            return []
        norm = _norm(text)
        hits: List[Dict[str, object]] = []
        for kw in self.keywords:
            for alias, raw in zip(kw.aliases, kw.raw_aliases):
                if not alias:
                    continue
                pos = norm.find(alias)
                if pos >= 0:
                    hits.append({
                        "id": kw.id, "action": kw.action, "name": kw.name,
                        "word": raw, "source": source,
                        "start": pos, "end": pos + len(alias),
                    })
                    break
        return hits

    def match_many(self, texts: Dict[str, str]) -> List[Dict[str, object]]:
        """按 {source: text} 批量匹配并去重（同一 id+source 只留第一次）。"""
        out: List[Dict[str, object]] = []
        seen: set[tuple[str, str]] = set()
        for source, text in texts.items():
            for hit in self.match(text, source):
                key = (str(hit["id"]), source)
                if key in seen:
                    continue
                seen.add(key)
                out.append(hit)
        return out