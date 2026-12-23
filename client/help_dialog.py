"""帮助说明对话框：界面使用 + 接口调用示例（文案随界面语言切换，配色随明暗皮肤）。"""
from __future__ import annotations

import html as html_mod
import re

from PyQt5.QtWidgets import QDialog, QTabWidget, QTextBrowser, QVBoxLayout

try:  # 允许被直接引用（补充项目根目录到 sys.path）
    from shared.i18n import T
    from shared.theme import load_theme
except ModuleNotFoundError:  # pragma: no cover
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from shared.i18n import T
    from shared.theme import load_theme

# 与 client_qt 同一套视觉规范，这里只取帮助窗口用到的颜色
PALETTES = {
    "light": {
        "dialog": "#ffffff",        # 对话框底色
        "view_bg": "#ffffff",       # 标签页正文底色
        "border": "#e2e6ee",
        "text": "#1b2130",          # 正文主文字
        "body": "#333a47",          # 段落文字
        "heading": "#2563eb",       # 小标题
        "code_fg": "#1d4ed8",       # 行内代码
        "code_bg": "#f5f7fb",       # 代码块底色
        "code_block_fg": "#252c3a",
        "tab_bg": "#f3f5f9",
        "tab_fg": "#4b5566",
        "tab_sel_bg": "#ffffff",
        "tab_sel_fg": "#2563eb",
    },
    "dark": {
        "dialog": "#151a22",
        "view_bg": "#151a22",
        "border": "#232833",
        "text": "#dbe3ef",
        "body": "#c9d1de",
        "heading": "#8fb6ff",
        "code_fg": "#9fd3ff",
        "code_bg": "#0f1319",
        "code_block_fg": "#e2ecff",
        "tab_bg": "#1b2130",
        "tab_fg": "#c9d1de",
        "tab_sel_bg": "#22304a",
        "tab_sel_fg": "#ffffff",
    },
}

_PRE_RE = re.compile(r"<pre>(.*?)</pre>", re.S)


def _html_style(pal: dict[str, str]) -> str:
    """正文（标签页内 HTML）的配色，跟随当前皮肤。"""
    return (
        "<style>"
        f"body {{ color:{pal['body']}; font-size:13px; line-height:1.7; }}"
        f"h3 {{ color:{pal['heading']}; margin:16px 0 6px; font-size:14px; }}"
        f"p {{ color:{pal['body']}; margin:6px 0; }}"
        f"code {{ color:{pal['code_fg']}; font-family:Consolas,'Courier New',monospace; }}"
        "</style>"
    )


def _render(html_text: str, pal: dict[str, str]) -> str:
    """把 <pre> 换成带内边距的表格单元，避免代码贴边被裁切。"""

    def repl(match: re.Match) -> str:
        body = html_mod.escape(html_mod.unescape(match.group(1)))
        return (
            '<table width="100%" cellspacing="0" cellpadding="8" '
            f'style="background:{pal["code_bg"]};"><tr><td>'
            '<pre style="margin:0; white-space:pre-wrap; font-family:Consolas; '
            f'font-size:12px; color:{pal["code_block_fg"]};">{body}</pre>'
            "</td></tr></table>"
        )

    return _PRE_RE.sub(repl, html_text)


def _paragraph(text: str) -> str:
    return "<p>" + html_mod.escape(text).replace("\n", "<br>") + "</p>"


# 代码示例与协议字段在任何语言下都保持不变
CODE_SAMPLES = """
<pre># 健康检查
curl http://127.0.0.1:8000/health

# 可用人声
curl http://127.0.0.1:8000/api/v1/voices

# 文本对话（返回 JSON，含 reply 与 base64 音频）
curl -X POST "http://127.0.0.1:8000/api/v1/chat/text" \\
     -H "Content-Type: application/json" \\
     -d '{"session_id":"demo","text":"你好","voice":"kid_safety"}'

# 文本转语音导出（?binary=1 直接得到 WAV 文件）
curl -X POST "http://127.0.0.1:8000/api/v1/tts?binary=1" \\
     -H "Content-Type: application/json" \\
     -d '{"text":"同学们，过马路要走斑马线。","voice":"male_calm"}' -o tts.wav</pre>

<pre># TCP：帧格式 [4B 元数据长度 BE][JSON][负载]
{"session_id":"demo","mode":"text","text":"你好","stream":true}
{"cmd":"tts","text":"同学们，过马路要走斑马线。","voice":"kid_safety"}
{"cmd":"tts","text":"...","stream":true}      # 流式：audio* -> end
{"cmd":"voices"}                              # 人声列表

# 帧类型：transcript -> reply -> (sentence + audio)* -> end
# sentence 带当前句文字（index / total），可边播边上屏

# UDP：magic "QVC1" + type(1B) + txid(2B BE) + 字段
# type=8 文本对话（text_len + 文本 [+ voice_len + 人声 id]）
# type=9 文本转语音导出（同上），type=10 人声列表</pre>

<pre>import sys
sys.path.insert(0, "client")
from transports import HttpTransport        # 另有 TcpTransport / UdpTransport

tr = HttpTransport("127.0.0.1", 8000)
reply = tr.chat_stream(
    session_id="demo",
    text="你好",
    voice="kid_safety",
    on_sentence=lambda s, i, n: print("字幕:", s),
    on_audio=lambda pcm, sr: None,          # PCM16 分片，可直接播放
)
open("answer.wav", "wb").write(reply.wav)
open("tts.wav", "wb").write(tr.tts("同学们好", voice="male_calm").wav)</pre>
"""


class HelpDialog(QDialog):
    """帮助说明窗口（多标签），配色跟随客户端当前皮肤。"""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        pal = PALETTES[load_theme("client")]
        self.setWindowTitle(T("help.title"))
        self.resize(780, 640)
        self.setStyleSheet(
            f"QDialog {{ background:{pal['dialog']}; }}"
            f"QTabWidget::pane {{ border:1px solid {pal['border']}; border-radius:10px; }}"
            f"QTextBrowser {{ background:{pal['view_bg']}; color:{pal['text']};"
            f" border:1px solid {pal['border']}; border-radius:8px; padding:6px; }}"
            f"QTabBar::tab {{ background:{pal['tab_bg']}; color:{pal['tab_fg']}; padding:7px 16px;"
            f" border:1px solid {pal['border']}; border-bottom:none;"
            f" border-top-left-radius:8px; border-top-right-radius:8px; margin-right:2px; }}"
            f"QTabBar::tab:selected {{ background:{pal['tab_sel_bg']}; color:{pal['tab_sel_fg']}; }}"
        )

        usage_html = (
            _html_style(pal)
            + f"<h3>{html_mod.escape(T('help.h_usage'))}</h3>"
            + _paragraph(T("help.usage"))
            + f"<h3>{html_mod.escape(T('help.h_tips'))}</h3>"
            + _paragraph(T("help.tips"))
        )
        api_html = (
            _html_style(pal)
            + f"<h3>{html_mod.escape(T('help.h_api'))}</h3>"
            + _paragraph(T("help.api"))
            + CODE_SAMPLES
        )

        tabs = QTabWidget()
        for title, html in (
            (T("help.tab_usage"), usage_html),
            (T("help.tab_api"), api_html),
        ):
            view = QTextBrowser()
            view.setOpenExternalLinks(False)
            view.setHtml(_render(html, pal))
            tabs.addTab(view, title)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.addWidget(tabs)