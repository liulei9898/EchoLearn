"""多语言（i18n）：界面支持 8 种语言，词条见 assets/i18n/strings.json。

strings.json 里每个 key 对应一个长度 8 的数组，顺序与 LANGS 一致；
某个语言缺失（null/空串）时自动回退到简体中文，保证界面不会出现空白。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

LANGS: List[Tuple[str, str]] = [
    ("zh-CN", "简体中文"),
    ("zh-TW", "繁體中文"),
    ("en", "English"),
    ("ja", "日本語"),
    ("ko", "한국어"),
    ("es", "Español"),
    ("fr", "Français"),
    ("de", "Deutsch"),
]
DEFAULT_LANG = "zh-CN"


def assets_dir() -> Path:
    """开发态用项目 assets；打包后优先 exe 同目录 assets，其次用 PyInstaller 解压目录。"""
    if getattr(sys, "frozen", False):
        beside = Path(sys.executable).resolve().parent / "assets"
        if beside.exists():
            return beside
        return Path(getattr(sys, "_MEIPASS", beside)) / "assets"
    return Path(__file__).resolve().parent.parent / "assets"


def settings_path() -> Path:
    """语言等本地设置：源码态放项目根目录，打包后放 exe 同目录。"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent / "settings.json"
    return Path(__file__).resolve().parent.parent / "settings.json"


def _read_settings() -> Dict[str, Any]:
    try:
        return json.loads(settings_path().read_text(encoding="utf-8")) or {}
    except Exception:
        return {}


def load_lang() -> str:
    return str(_read_settings().get("lang") or DEFAULT_LANG)


def save_lang(lang: str) -> None:
    data = _read_settings()
    data["lang"] = lang
    try:
        settings_path().write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


class Translator:
    def __init__(self, lang: Optional[str] = None):
        self._raw: Dict[str, Any] = {}
        self.langs: List[str] = [code for code, _ in LANGS]
        self.index = 0
        self.lang = DEFAULT_LANG
        self.set_lang(lang or load_lang())

    def _load(self) -> None:
        try:
            raw = json.loads((assets_dir() / "i18n" / "strings.json").read_text(encoding="utf-8"))
        except Exception:
            raw = {}
        self.langs = list(raw.get("_langs") or self.langs)
        self._raw = raw

    def set_lang(self, lang: str) -> None:
        if not self._raw:
            self._load()
        self.lang = lang if lang in self.langs else DEFAULT_LANG
        self.index = self.langs.index(self.lang)

    def t(self, key: str, **kw: Any) -> str:
        row = self._raw.get(key)
        text = ""
        if isinstance(row, list) and row:
            text = str(row[min(self.index, len(row) - 1)] or "")
            if not text:
                text = str(row[0] or "")
        if not text:
            text = key
        if kw:
            try:
                text = text.format(**kw)
            except Exception:
                pass
        return text


_T = Translator()


def T(key: str, **kw: Any) -> str:  # noqa: N802 - 简短的全局取词函数
    return _T.t(key, **kw)


def set_lang(lang: str) -> None:
    _T.set_lang(lang)


def current_lang() -> str:
    return _T.lang