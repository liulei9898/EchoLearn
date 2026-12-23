"""settings.json 通用读写（语言、皮肤、上次使用的配置等本地偏好）。

源码运行时文件在项目根目录，打包后在与 exe 同目录，和语言/皮肤共用同一份。
"""
from __future__ import annotations

import json
from typing import Any, Dict

from .i18n import settings_path


def load_settings() -> Dict[str, Any]:
    try:
        return json.loads(settings_path().read_text(encoding="utf-8")) or {}
    except Exception:
        return {}


def get_setting(key: str, default: Any = None) -> Any:
    value = load_settings().get(key)
    return default if value in (None, "") else value


def set_setting(key: str, value: Any) -> None:
    data = load_settings()
    data[key] = value
    try:
        settings_path().write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass