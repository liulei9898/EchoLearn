"""明暗皮肤偏好：服务端 / 客户端各记一个键，存放在 settings.json。

两套界面都支持浅色（light）与深色（dark），切换后原地重建界面即可生效；
这里只负责读写偏好，具体色板由各自界面模块定义（tkinter / Qt 各一套）。
"""
from __future__ import annotations

import json
from typing import Dict

from .i18n import settings_path

THEMES = ("light", "dark")
# 未设置时的默认皮肤：服务端沿用浅色，客户端沿用深色
DEFAULTS: Dict[str, str] = {"server": "light", "client": "dark"}


def _read() -> Dict[str, object]:
    try:
        return json.loads(settings_path().read_text(encoding="utf-8")) or {}
    except Exception:
        return {}


def load_theme(app: str) -> str:
    """读取指定程序的皮肤偏好（"light" / "dark"）。"""
    theme = str(_read().get(f"theme_{app}") or DEFAULTS.get(app, "light"))
    return theme if theme in THEMES else DEFAULTS.get(app, "light")


def save_theme(app: str, theme: str) -> None:
    """保存皮肤偏好，下次启动或切换后生效。"""
    if theme not in THEMES:
        return
    data = _read()
    data[f"theme_{app}"] = theme
    try:
        settings_path().write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass