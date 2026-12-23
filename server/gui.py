"""服务端图形界面（tkinter + sv-ttk 浅色主题）。

选择配置与协议 → 一键启动/停止 HTTP/TCP/UDP 服务，实时显示模型状态与日志，
自带文本/语音自测，方便确认 Unity 侧可用的接口是否就绪。

注：这里刻意不用 PyQt5 —— 打包后 Qt5Core.dll 与 ctranslate2 在同进程内会冲突，
     导致加载 Whisper 模型时进程崩溃，故改用 Python 自带 tkinter + sv-ttk 皮肤。
"""
from __future__ import annotations

import asyncio
import base64
import io
import logging
import queue
import sys
import threading
import time
import tkinter as tk
import uuid
import wave
from pathlib import Path
from tkinter import messagebox, ttk
from typing import Dict, List, Tuple

import numpy as np
import sv_ttk
import uvicorn

from .config import ROOT, load_config
from .engine import ConversationEngine
from .http_server import create_app
from .models_registry import (
    DownloadCancelled,
    ModelEntry,
    active_model_id,
    active_model_path,
    download_model,
    is_downloaded,
    load_catalog,
    local_model_path,
    models_dir,
    set_active_model,
)
from .tcp_server import TcpVoiceServer
from .udp_server import UdpVoiceServer
from .voices import load_voices
from shared.i18n import LANGS, T, current_lang, save_lang
from shared.settings import get_setting, set_setting
from shared.theme import load_theme, save_theme

DEFAULT_PORTS = {"http": 8000, "tcp": 8001, "udp": 8002}

# ---------------- 视觉规范：两套色板（浅色专业风 / 深色夜间风）
FONT = "Microsoft YaHei UI"
MONO = "Consolas"

PALETTES = {
    "light": {
        "PAGE": "#f3f5f9",          # 页面底色
        "CARD": "#ffffff",          # 卡片底色
        "BORDER": "#e2e6ee",        # 卡片描边
        "TEXT": "#1b2130",          # 主文字
        "MUTED": "#6b7385",         # 次要文字
        "ACCENT": "#2563eb",        # 强调蓝
        "ACCENT_SOFT": "#eaf0ff",   # 强调浅底
        "ACCENT_SOFT_HOVER": "#dbe7ff",
        "OK": "#18a058",            # 成功绿
        "ERR": "#d93026",           # 失败红
        "ERR_SOFT": "#fdecec",
        "BUSY": "#d97706",          # 进行中橙
        "LOG_BG": "#fbfcfe",        # 日志底色
        "LOG_FG": "#333a47",        # 日志文字
    },
    "dark": {
        "PAGE": "#12151b",
        "CARD": "#171a21",
        "BORDER": "#232833",
        "TEXT": "#e6ebf3",
        "MUTED": "#8b95a7",
        "ACCENT": "#4f8cff",
        "ACCENT_SOFT": "#1e2a40",
        "ACCENT_SOFT_HOVER": "#24395c",
        "OK": "#3ddc97",
        "ERR": "#e05a5a",
        "ERR_SOFT": "#3a2024",
        "BUSY": "#f0b429",
        "LOG_BG": "#10131a",
        "LOG_FG": "#c9d1de",
    },
}

# 当前生效的皮肤与颜色（模块级，重建界面时按色板刷新）
THEME = "light"
PAGE = CARD = BORDER = TEXT = MUTED = ACCENT = ACCENT_SOFT = ""
ACCENT_SOFT_HOVER = OK = ERR = ERR_SOFT = BUSY = LOG_BG = LOG_FG = ""


def apply_palette(theme: str) -> str:
    """切换当前色板（需重建界面后才会作用到已创建的控件）。"""
    global THEME, PAGE, CARD, BORDER, TEXT, MUTED, ACCENT, ACCENT_SOFT
    global ACCENT_SOFT_HOVER, OK, ERR, ERR_SOFT, BUSY, LOG_BG, LOG_FG
    THEME = theme if theme in PALETTES else "light"
    p = PALETTES[THEME]
    PAGE, CARD, BORDER, TEXT, MUTED = p["PAGE"], p["CARD"], p["BORDER"], p["TEXT"], p["MUTED"]
    ACCENT, ACCENT_SOFT = p["ACCENT"], p["ACCENT_SOFT"]
    ACCENT_SOFT_HOVER = p["ACCENT_SOFT_HOVER"]
    OK, ERR, ERR_SOFT, BUSY = p["OK"], p["ERR"], p["ERR_SOFT"], p["BUSY"]
    LOG_BG, LOG_FG = p["LOG_BG"], p["LOG_FG"]
    return THEME


apply_palette(load_theme("server"))

# ---------------------------------------------------------------- 服务线程
class ServerThread(threading.Thread):
    def __init__(self, events: "queue.Queue", cfg_path: str, protocols: List[str],
                 host: str, ports: Dict[str, int], voice: str = "",
                 commands: "queue.Queue | None" = None, model_path: str = "",
                 tts_engine: str = ""):
        super().__init__(daemon=True)
        self.events = events
        self.cfg_path = cfg_path
        self.protocols = protocols
        self.host = host
        self.ports = ports
        self.voice = voice
        self.model_path = model_path
        self.tts_engine = tts_engine
        self.commands = commands if commands is not None else queue.Queue()
        self.stop_flag = threading.Event()
        self._uv: uvicorn.Server | None = None

    def stop(self) -> None:
        self.stop_flag.set()
        if self._uv is not None:
            self._uv.should_exit = True

    def run(self) -> None:  # noqa: D102
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(self._main())
        except Exception as exc:
            self.events.put(("failed", str(exc)))
        finally:
            try:
                loop.close()
            except Exception:
                pass
            self.events.put(("stopped", None))

    async def _main(self) -> None:
        cfg = load_config(self.cfg_path)
        cfg.server.enable = list(self.protocols)
        cfg.server.host = self.host
        cfg.server.http_port = self.ports["http"]
        cfg.server.tcp_port = self.ports["tcp"]
        cfg.server.udp_port = self.ports["udp"]
        if self.voice:
            cfg.tts.voice = self.voice
        if self.model_path:  # 界面里选中的对话模型，覆盖配置文件
            cfg.llm.model_path = self.model_path
        if self.tts_engine:  # 界面里选中的语音模型（TTS 引擎），覆盖配置文件
            cfg.tts.engine = self.tts_engine

        log = logging.getLogger("server.gui")
        log.info("读取配置: %s", self.cfg_path)
        log.info("加载模型，请稍候（首次约 10~60 秒）...")
        t0 = time.time()
        engine = await asyncio.get_running_loop().run_in_executor(None, ConversationEngine, cfg)
        info = engine.info()
        info["load_seconds"] = round(time.time() - t0, 1)

        http_srv = None
        if "http" in cfg.server.enable:
            app = create_app(engine, cfg.server)
            uv_cfg = uvicorn.Config(app, host=cfg.server.host, port=cfg.server.http_port,
                                    log_level="warning", access_log=False)
            http_srv = uvicorn.Server(uv_cfg)
            self._uv = http_srv
            asyncio.create_task(http_srv.serve(), name="http")
            log.info("HTTP 服务已启动 http://%s:%s", cfg.server.host, cfg.server.http_port)

        tcp_srv = None
        if "tcp" in cfg.server.enable:
            tcp_srv = TcpVoiceServer(engine, cfg.server)
            await tcp_srv.start()
            log.info("TCP 服务已启动 %s:%s", cfg.server.host, cfg.server.tcp_port)

        udp_srv = None
        if "udp" in cfg.server.enable:
            udp_srv = UdpVoiceServer(engine, cfg.server)
            await udp_srv.start()
            log.info("UDP 服务已启动 %s:%s", cfg.server.host, cfg.server.udp_port)

        self.events.put(("ready", {
            "info": info,
            "host": cfg.server.host,
            "ports": {"http": cfg.server.http_port, "tcp": cfg.server.tcp_port,
                      "udp": cfg.server.udp_port},
            "enable": list(cfg.server.enable),
        }))

        while not self.stop_flag.is_set():
            try:  # 运行中也能切换默认人声（客户端不指定 voice 时生效）
                kind, value = self.commands.get_nowait()
                if kind == "voice" and engine.set_default_voice(str(value)):
                    log.info("默认人声已切换: %s", value)
                elif kind == "tts_engine":  # 运行中热切换语音模型
                    log.info(T("server.tts_switching", name=str(value)))
                    try:
                        info = await engine.switch_tts(str(value))
                        log.info(T("server.tts_switched",
                                   name=str(info.get("engine") or info.get("voice") or value)))
                    except Exception as exc:
                        log.error("切换语音模型失败: %s", exc)
            except queue.Empty:
                pass
            await asyncio.sleep(0.3)

        log.info("正在停止服务 ...")
        if http_srv is not None:
            http_srv.should_exit = True
            await asyncio.sleep(0.3)
        if tcp_srv is not None:
            await tcp_srv.stop()
        if udp_srv is not None:
            await udp_srv.stop()
        engine.close()
        log.info("服务已停止")


# ---------------------------------------------------------------- 主窗口
class ServerWindow:
    def __init__(self, root: tk.Tk, cfg_path: str | None = None) -> None:
        self.root = root
        self.worker: ServerThread | None = None
        self.events: "queue.Queue" = queue.Queue()
        self.logs: "queue.Queue" = queue.Queue()
        self.commands: "queue.Queue" = queue.Queue()
        self.ports = dict(DEFAULT_PORTS)
        self.session_id = f"srv-test-{uuid.uuid4().hex[:6]}"
        self._recording = False
        self._rec_frames: list[np.ndarray] = []
        self._rec_stream = None
        self._busy = False
        self._tray = None            # pystray 图标（首次最小化时创建）
        self._tray_hint_shown = False
        self._last_ready: dict | None = None   # 最近一次就绪信息（换皮肤重建界面时恢复状态用）

        self._install_logging()
        self._build(cfg_path)
        self._setup_tray()
        self.root.after(120, self._pump)
        self._append_log(T("server.ready_log"))

    # ------------------------------------------------------------------ 构件
    def _card(self, parent: tk.Widget, title: str | None = None) -> tk.Frame:
        """白底描边卡片，返回内部容器。"""
        shell = tk.Frame(parent, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
        shell.pack(fill="x", pady=(0, 10))
        inner = tk.Frame(shell, bg=CARD)
        inner.pack(fill="both", expand=True, padx=16, pady=12)
        if title:
            tk.Label(inner, text=title, bg=CARD, fg=TEXT, font=(FONT, 10, "bold")).pack(anchor="w", pady=(0, 8))
        return inner

    def _kv_row(self, parent: tk.Frame, name: str) -> tk.Label:
        row = tk.Frame(parent, bg=CARD)
        row.pack(fill="x", pady=1)
        tk.Label(row, text=name, bg=CARD, fg=MUTED, font=(FONT, 9), width=7, anchor="w").pack(side="left")
        value = tk.Label(row, text="—", bg=CARD, fg=TEXT, font=(FONT, 9), anchor="w", justify="left")
        value.pack(side="left", fill="x", expand=True)
        return value

    # ------------------------------------------------------------------ 界面
    def _build(self, cfg_path: str | None) -> None:
        self.root.title(T("server.title"))
        self.root.geometry("1120x850")
        self.root.minsize(1040, 830)
        self.root.configure(bg=PAGE)

        outer = tk.Frame(self.root, bg=PAGE)
        outer.pack(fill="both", expand=True, padx=20, pady=16)

        # ---------- 顶部标题
        head = tk.Frame(outer, bg=PAGE)
        head.pack(fill="x", pady=(0, 10))
        logo_path = ROOT / "assets" / "logo.png"
        if logo_path.exists():
            try:
                img = tk.PhotoImage(file=str(logo_path))
                factor = max(1, round(img.width() / 40))
                self._logo_img = img.subsample(factor, factor)
                tk.Label(head, image=self._logo_img, bg=PAGE).pack(side="left", padx=(0, 10))
            except Exception:
                pass
        tk.Label(head, text=T("server.head"), bg=PAGE, fg=TEXT,
                 font=(FONT, 15, "bold")).pack(side="left")
        ttk.Button(head, text=T("server.help_btn"), command=self._show_help).pack(side="right")
        self.cbo_theme = ttk.Combobox(head, state="readonly", width=6,
                                      values=[T("theme.light"), T("theme.dark")])
        self.cbo_theme.current(0 if THEME == "light" else 1)
        self.cbo_theme.pack(side="right", padx=(0, 8))
        self.cbo_theme.bind("<<ComboboxSelected>>", lambda _e: self._change_theme())
        tk.Label(head, text=T("theme.label"), bg=PAGE, fg=MUTED,
                 font=(FONT, 9)).pack(side="right", padx=(0, 6))
        self._cfg_path = cfg_path

        body = tk.Frame(outer, bg=PAGE)
        body.pack(fill="both", expand=True)
        left = tk.Frame(body, bg=PAGE, width=470)
        left.pack(side="left", fill="y", padx=(0, 14))
        left.pack_propagate(False)
        right = tk.Frame(body, bg=PAGE)
        right.pack(side="left", fill="both", expand=True)

        # ---------- 服务设置
        box = self._card(left, T("server.card_settings"))
        r1 = tk.Frame(box, bg=CARD)
        r1.pack(fill="x")
        tk.Label(r1, text=T("server.cfg"), bg=CARD, fg=MUTED, font=(FONT, 9)).pack(side="left")
        self.cbo_cfg = ttk.Combobox(r1, state="readonly", width=26)
        self.cbo_cfg.pack(side="left", padx=(10, 0), fill="x", expand=True)
        cfg_files = sorted(ROOT.glob("config*.yaml"))
        self._cfg_paths = {f.name: str(f) for f in cfg_files}
        names = [f.name for f in cfg_files]
        self.cbo_cfg["values"] = names
        # 优先级：命令行指定 > 上次用过的配置 > 自然音色配置（config.8gb.yaml）> 其它
        preferred = Path(cfg_path).name if cfg_path else str(get_setting("server_cfg", ""))
        chosen = preferred if preferred in names else ""
        if not chosen:
            for cand in ("config.8gb.yaml", "config.yaml"):
                if cand in names:
                    chosen = cand
                    break
        if not chosen and names:
            chosen = names[0]
        if chosen:
            self.cbo_cfg.set(chosen)
        self.cbo_cfg.bind("<<ComboboxSelected>>", lambda _e: self._pick_cfg())

        r2 = tk.Frame(box, bg=CARD)
        r2.pack(fill="x", pady=(9, 0))
        tk.Label(r2, text=T("server.protocols"), bg=CARD, fg=MUTED, font=(FONT, 9)).pack(side="left")
        self.var_http = tk.BooleanVar(value=True)
        self.var_tcp = tk.BooleanVar(value=True)
        self.var_udp = tk.BooleanVar(value=True)
        for text, var in (("HTTP", self.var_http), ("TCP", self.var_tcp), ("UDP", self.var_udp)):
            ttk.Checkbutton(r2, text=text, variable=var).pack(side="left", padx=(8, 0))

        r3 = tk.Frame(box, bg=CARD)
        r3.pack(fill="x", pady=(9, 0))
        tk.Label(r3, text=T("server.ports"), bg=CARD, fg=MUTED, font=(FONT, 9)).pack(side="left")
        self.sp_http = ttk.Spinbox(r3, from_=1, to=65535, width=7)
        self.sp_tcp = ttk.Spinbox(r3, from_=1, to=65535, width=7)
        self.sp_udp = ttk.Spinbox(r3, from_=1, to=65535, width=7)
        for sp, v in ((self.sp_http, 8000), (self.sp_tcp, 8001), (self.sp_udp, 8002)):
            sp.set(str(v))
            sp.pack(side="left", padx=(8, 0))

        r4 = tk.Frame(box, bg=CARD)
        r4.pack(fill="x", pady=(9, 0))
        tk.Label(r4, text=T("server.host"), bg=CARD, fg=MUTED, font=(FONT, 9)).pack(side="left")
        self.ed_host = ttk.Entry(r4, width=15)
        self.ed_host.insert(0, "0.0.0.0")
        self.ed_host.pack(side="left", padx=(10, 0), fill="x", expand=True)

        r4b = tk.Frame(box, bg=CARD)
        r4b.pack(fill="x", pady=(9, 0))
        tk.Label(r4b, text=T("server.voice"), bg=CARD, fg=MUTED, font=(FONT, 9)).pack(side="left")
        self.cbo_voice = ttk.Combobox(r4b, state="readonly", width=26)
        self.cbo_voice.pack(side="left", padx=(10, 0), fill="x", expand=True)
        self.cbo_voice.bind("<<ComboboxSelected>>", lambda _e: self._apply_voice())
        self._voice_items: List = []

        r4d = tk.Frame(box, bg=CARD)
        r4d.pack(fill="x", pady=(9, 0))
        tk.Label(r4d, text=T("model.label"), bg=CARD, fg=MUTED, font=(FONT, 9)).pack(side="left")
        self.cbo_model = ttk.Combobox(r4d, state="readonly", width=20)
        self.cbo_model.pack(side="left", padx=(10, 0), fill="x", expand=True)
        self.cbo_model.bind("<<ComboboxSelected>>", lambda _e: self._apply_model())
        ttk.Button(r4d, text=T("model.manage"), width=9, command=self._open_models).pack(side="left", padx=(6, 0))
        self._model_items: List = []

        r4e = tk.Frame(box, bg=CARD)
        r4e.pack(fill="x", pady=(9, 0))
        tk.Label(r4e, text=T("server.tts_model"), bg=CARD, fg=MUTED, font=(FONT, 9)).pack(side="left")
        self.cbo_tts_model = ttk.Combobox(r4e, state="readonly", width=20)
        self.cbo_tts_model.pack(side="left", padx=(10, 0), fill="x", expand=True)
        self.cbo_tts_model.bind("<<ComboboxSelected>>", lambda _e: self._apply_tts_model())
        ttk.Button(r4e, text=T("server.refresh"), width=6,
                   command=self._refresh_tts_models).pack(side="left", padx=(6, 0))
        self._tts_items: List[Tuple[str, str, bool]] = []
        self._tts_cfg = None

        r4c = tk.Frame(box, bg=CARD)
        r4c.pack(fill="x", pady=(9, 12))
        tk.Label(r4c, text=T("common.language"), bg=CARD, fg=MUTED, font=(FONT, 9)).pack(side="left")
        self.cbo_lang = ttk.Combobox(r4c, state="readonly", width=18,
                                     values=[name for _code, name in LANGS])
        self.cbo_lang.pack(side="left", padx=(10, 0), fill="x", expand=True)
        lang_idx = next((i for i, (code, _n) in enumerate(LANGS) if code == current_lang()), 0)
        self.cbo_lang.current(lang_idx)
        self.cbo_lang.bind("<<ComboboxSelected>>", lambda _e: self._change_lang())

        self.btn_start = ttk.Button(box, text=T("server.start"), style="Accent.TButton", command=self._toggle)
        self.btn_start.pack(fill="x")

        # ---------- 运行状态
        box2 = self._card(left, T("server.card_status"))
        srow = tk.Frame(box2, bg=CARD)
        srow.pack(fill="x", pady=(0, 8))
        self.dot = tk.Label(srow, text="●", bg=CARD, fg=MUTED, font=(FONT, 12))
        self.dot.pack(side="left")
        self.lbl_state = tk.Label(srow, text=T("server.state_idle"), bg=CARD, fg=MUTED, font=(FONT, 10, "bold"), anchor="w")
        self.lbl_state.pack(side="left", padx=(6, 0))
        self.lbl_llm = self._kv_row(box2, "LLM")
        self.lbl_stt = self._kv_row(box2, "STT")
        self.lbl_tts = self._kv_row(box2, "TTS")
        self.lbl_addr = self._kv_row(box2, T("server.addr"))

        # ---------- 自测
        box3 = self._card(left, T("server.card_test"))
        r5 = tk.Frame(box3, bg=CARD)
        r5.pack(fill="x")
        self.ed_test = ttk.Entry(r5)
        self.ed_test.pack(side="left", fill="x", expand=True)
        self.ed_test.bind("<Return>", lambda _e: self._test_text())
        ttk.Button(r5, text=T("common.send"), command=self._test_text).pack(side="left", padx=(8, 0))
        r6 = tk.Frame(box3, bg=CARD)
        r6.pack(fill="x", pady=(8, 0))
        self.btn_mic = tk.Button(r6, text=T("server.talk"), bg=ACCENT_SOFT, fg=ACCENT, relief="flat",
                                 activebackground=ACCENT_SOFT_HOVER, activeforeground=ACCENT,
                                 font=(FONT, 10), padx=12, pady=5, cursor="hand2", bd=0)
        self.btn_mic.pack(side="left")
        self.btn_mic.bind("<ButtonPress-1>", lambda _e: self._mic_down())
        self.btn_mic.bind("<ButtonRelease-1>", lambda _e: self._mic_up())
        self.lbl_test = tk.Label(box3, text=T("server.test_idle"), bg=CARD, fg=MUTED, font=(FONT, 9),
                                 anchor="w", justify="left", wraplength=410)
        self.lbl_test.pack(fill="x", pady=(8, 0))

        # ---------- 日志
        shell = tk.Frame(right, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
        shell.pack(fill="both", expand=True)
        inner = tk.Frame(shell, bg=CARD)
        inner.pack(fill="both", expand=True, padx=16, pady=14)
        lbar = tk.Frame(inner, bg=CARD)
        lbar.pack(fill="x", pady=(0, 8))
        tk.Label(lbar, text=T("server.card_log"), bg=CARD, fg=TEXT, font=(FONT, 10, "bold")).pack(side="left")
        ttk.Button(lbar, text=T("common.clear"), width=6, command=self._clear_log).pack(side="right")
        wrap = tk.Frame(inner, bg=CARD)
        wrap.pack(fill="both", expand=True)
        self.txt_log = tk.Text(wrap, bg=LOG_BG, fg=LOG_FG, insertbackground=TEXT, relief="flat",
                               font=(MONO, 9), wrap="word", padx=10, pady=8,
                               highlightbackground=BORDER, highlightthickness=1)
        bar = ttk.Scrollbar(wrap, orient="vertical", command=self.txt_log.yview)
        self.txt_log.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        self.txt_log.pack(side="left", fill="both", expand=True)

        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self._apply_cfg()

    # ------------------------------------------------------------------ 配置
    def _apply_cfg(self) -> None:
        if self.worker is not None:
            return
        path = self._cfg_paths.get(self.cbo_cfg.get())
        if not path:
            return
        try:
            cfg = load_config(path)
        except Exception as exc:
            self._append_log(T("server.cfg_read_error", err=exc))
            return
        self.sp_http.set(str(cfg.server.http_port))
        self.sp_tcp.set(str(cfg.server.tcp_port))
        self.sp_udp.set(str(cfg.server.udp_port))
        self.ed_host.delete(0, "end")
        self.ed_host.insert(0, cfg.server.host)
        self._cfg_model_path = cfg.llm.model_path
        self._load_voice_choices(cfg)
        self._load_model_choices(cfg.llm.model_path)
        self._load_tts_model_choices(cfg)
        if cfg.tts.engine.lower() != "cosyvoice2":
            self._append_log(T("server.tts_engine_hint", cfg=self.cbo_cfg.get(), engine=cfg.tts.engine))

    def _pick_cfg(self) -> None:
        """用户切换配置文件：应用并记住，下次打开仍用这一份。"""
        if self.worker is not None:
            return
        name = self.cbo_cfg.get()
        self._apply_cfg()
        if name:
            set_setting("server_cfg", name)

    def _load_voice_choices(self, cfg) -> None:  # noqa: ANN001
        """按配置里的人声清单刷新下拉框。"""
        try:
            self._voice_items = load_voices(cfg.tts)
        except Exception:
            self._voice_items = []
        self.cbo_voice["values"] = [f"{v.name}（{v.id}）" for v in self._voice_items]
        idx = next((i for i, v in enumerate(self._voice_items) if v.id == cfg.tts.voice), 0)
        if self._voice_items:
            self.cbo_voice.current(idx)

    def _apply_voice(self) -> None:
        idx = self.cbo_voice.current()
        if idx < 0 or idx >= len(self._voice_items):
            return
        vid = self._voice_items[idx].id
        if self.worker is not None:  # 服务已启动：热切换默认人声
            self.worker.commands.put(("voice", vid))
            self._append_log(T("server.voice_switched", voice=vid))

    # ------------------------------------------------------------------ 大模型
    def _load_model_choices(self, cfg_model_path: str = "") -> None:
        """刷新「对话模型」下拉：只列已下载的模型，另加当前生效的本地模型。"""
        entries, _endpoints = load_catalog()
        self._model_items = []  # [(显示名, ModelEntry|None, 路径)]
        for entry in entries:
            path = local_model_path(entry)
            if path:
                self._model_items.append((entry.name, entry, path))
        current = active_model_path() or cfg_model_path or getattr(self, "_cfg_model_path", "")
        if current:
            current = str(Path(current))
            if not any(p.lower() == current.lower() for _n, _e, p in self._model_items):
                # 配置文件里指定的、或手工放进 models/ 的模型
                self._model_items.insert(0, (Path(current).name, None, current))

        if not self._model_items:
            self.cbo_model["values"] = [T("model.none")]
            self.cbo_model.current(0)
            return
        self.cbo_model["values"] = [name for name, _e, _p in self._model_items]
        idx = 0
        if current:
            idx = next((i for i, (_n, _e, p) in enumerate(self._model_items)
                        if p.lower() == current.lower()), 0)
        self.cbo_model.current(idx)

    def _selected_model_path(self) -> str:
        idx = self.cbo_model.current()
        if idx < 0 or idx >= len(self._model_items):
            return ""
        return self._model_items[idx][2]

    # ------------------------------------------------------------------ 语音模型
    def _tts_choice_items(self, cfg) -> List[Tuple[str, str, bool]]:  # noqa: ANN001
        """可选语音模型（TTS 引擎）及本地是否就绪。"""
        cosy_ready = (Path(cfg.tts.cosyvoice_dir) / "cosyvoice").exists() and \
            Path(cfg.tts.cosyvoice_model).exists()
        piper_ready = Path(cfg.tts.voice_model).exists()
        return [("cosyvoice2", "CosyVoice2-0.5B", cosy_ready), ("piper", "Piper", piper_ready)]

    def _load_tts_model_choices(self, cfg) -> None:  # noqa: ANN001
        self._tts_items = self._tts_choice_items(cfg)
        self.cbo_tts_model["values"] = [
            name + ("" if ready else T("client.model_not_ready_mark"))
            for _mid, name, ready in self._tts_items
        ]
        engine = str(get_setting("tts_engine") or cfg.tts.engine).lower()
        idx = next((i for i, (mid, _n, _r) in enumerate(self._tts_items) if mid == engine), 0)
        if self._tts_items:
            self.cbo_tts_model.current(idx)
        self._tts_cfg = cfg  # 「刷新」按钮重新检测时用

    def _selected_tts_engine(self) -> str:
        idx = self.cbo_tts_model.current()
        if idx < 0 or idx >= len(getattr(self, "_tts_items", [])):
            return ""
        return self._tts_items[idx][0]

    def _refresh_tts_models(self) -> None:
        if self._tts_cfg is not None:
            self._load_tts_model_choices(self._tts_cfg)

    def _apply_tts_model(self) -> None:
        """切换语音模型：运行中热切换，未启动则记录到 settings 供下次启动使用。"""
        idx = self.cbo_tts_model.current()
        if idx < 0 or idx >= len(getattr(self, "_tts_items", [])):
            return
        engine_id, name, ready = self._tts_items[idx]
        if not ready:
            self._append_log(T("client.model_not_ready", name=name))
            return
        set_setting("tts_engine", engine_id)
        if self.worker is not None:
            self.worker.commands.put(("tts_engine", engine_id))
            self._append_log(T("server.tts_switching", name=name))
        else:
            self._append_log(f"{T('model.switched')}：{name}")

    def _apply_model(self) -> None:
        idx = self.cbo_model.current()
        if idx < 0 or idx >= len(self._model_items):
            return
        name, entry, path = self._model_items[idx]
        set_active_model(entry, path)
        suffix = T("model.restart_hint")
        if self.worker is not None:
            suffix = T("model.restart_running")
        self._append_log(f"{T('model.switched')}：{name} · {suffix}")

    def _open_models(self) -> None:
        model_dialog = ModelDialog(self.root, on_change=self._load_model_choices)
        self._model_dialog = model_dialog  # 强引用，避免被回收

    def _change_lang(self) -> None:
        """切换界面语言：写入 settings.json，下次打开服务端窗口生效。"""
        idx = self.cbo_lang.current()
        if idx < 0:
            return
        code = LANGS[idx][0]
        if code == current_lang():
            return
        save_lang(code)
        self._append_log(T("server.lang_restart"))

    def _selected_voice(self) -> str:
        idx = self.cbo_voice.current()
        if idx < 0 or idx >= len(self._voice_items):
            return ""
        return self._voice_items[idx].id

    def _ports(self) -> Dict[str, int]:
        def _port(widget: ttk.Spinbox, default: int) -> int:
            try:  # 输入框被清空或填了非数字时回退到默认端口，避免启动时抛异常
                return int(str(widget.get()).strip() or default)
            except ValueError:
                return default

        return {"http": _port(self.sp_http, 8000),
                "tcp": _port(self.sp_tcp, 8001),
                "udp": _port(self.sp_udp, 8002)}

    # ------------------------------------------------------------------ 启停
    def _toggle(self) -> None:
        if self.worker is None:
            self._start()
        else:
            self._stop()

    def _start(self) -> None:
        protocols = [n for n, v in (("http", self.var_http), ("tcp", self.var_tcp),
                                    ("udp", self.var_udp)) if v.get()]
        if not protocols:
            messagebox.showwarning(T("common.hint"), T("server.need_protocol"))
            return
        path = self._cfg_paths.get(self.cbo_cfg.get())
        if not path:
            messagebox.showwarning(T("common.hint"), T("server.need_config"))
            return
        set_setting("server_cfg", self.cbo_cfg.get())
        self.ports = self._ports()
        self.worker = ServerThread(self.events, path, protocols,
                                   self.ed_host.get().strip() or "0.0.0.0", self.ports,
                                   voice=self._selected_voice(), commands=self.commands,
                                   model_path=self._selected_model_path(),
                                   tts_engine=self._selected_tts_engine())
        self.worker.start()
        self.dot.config(fg=BUSY)
        self.lbl_state.config(text=T("server.loading_model"), fg=BUSY)
        self.btn_start.config(text=T("server.stop"), style="Accent.TButton")
        self._set_inputs(False)

    def _stop(self) -> None:
        if self.worker is not None:
            self.btn_start.config(text=T("server.state_stopping"), state="disabled")
            self.dot.config(fg=BUSY)
            self.lbl_state.config(text=T("server.state_stopping"), fg=BUSY)
            self.worker.stop()

    def _set_inputs(self, enabled: bool) -> None:
        self.cbo_cfg.config(state="readonly" if enabled else "disabled")
        self.cbo_model.config(state="readonly" if enabled else "disabled")
        self.cbo_tts_model.config(state="readonly" if enabled else "disabled")
        for w in (self.sp_http, self.sp_tcp, self.sp_udp, self.ed_host):
            w.config(state="normal" if enabled else "disabled")
        self.btn_start.config(state="normal")

    def _on_ready(self, payload: dict) -> None:
        self._last_ready = payload
        info = payload["info"]
        ports = payload["ports"]
        self.ports = dict(ports)
        self.sp_http.set(str(ports["http"]))
        self.sp_tcp.set(str(ports["tcp"]))
        self.sp_udp.set(str(ports["udp"]))
        llm, stt, tts = info.get("llm", {}), info.get("stt", {}), info.get("tts", {})
        self.dot.config(fg=OK)
        self.lbl_state.config(text=f"{T('server.state_running')} · {info.get('load_seconds', 0)}s", fg=OK)
        self.lbl_llm.config(
            text=f"{llm.get('model')} · GPU {llm.get('gpu_offload')} · ctx {llm.get('n_ctx')}")
        self.lbl_stt.config(text=f"{stt.get('model')} · {stt.get('device')}/{stt.get('compute_type')}")
        self.lbl_tts.config(text=f"{tts.get('engine', 'piper')} · {tts.get('voice')} · {tts.get('sample_rate')}Hz")
        enabled = payload["enable"]
        self.lbl_addr.config(
            text="  ".join(f"{p.upper()} {payload['host']}:{ports[p]}" for p in enabled))
        self.btn_start.config(text=T("server.stop"), state="normal", style="Accent.TButton")
        self._append_log(T("server.ready_hint"))

    def _on_failed(self, message: str) -> None:
        self._append_log(f"{T('server.start_failed')}: {message}")
        self.dot.config(fg=ERR)
        self.lbl_state.config(text=T("client.err_fail_title"), fg=ERR)
        messagebox.showerror(T("server.start_failed"), message)

    def _on_stopped(self) -> None:
        self.worker = None
        self._last_ready = None
        self.dot.config(fg=MUTED)
        self.lbl_state.config(text=T("server.state_idle"), fg=MUTED)
        for lb in (self.lbl_llm, self.lbl_stt, self.lbl_tts, self.lbl_addr):
            lb.config(text="—")
        self.btn_start.config(text=T("server.start"), state="normal", style="Accent.TButton")
        self._set_inputs(True)

    # ------------------------------------------------------------------ 自测
    def _test_text(self) -> None:
        text = self.ed_test.get().strip()
        if not text:
            return
        self.ed_test.delete(0, "end")
        self._run_test(text=text)

    def _mic_down(self) -> None:
        if self.worker is None or self._busy:
            return
        try:
            import sounddevice as sd

            self._rec_frames = []

            def cb(indata, frames, time_info, status):  # noqa: ANN001
                self._rec_frames.append(indata.copy())

            self._rec_stream = sd.InputStream(samplerate=16000, channels=1, dtype="int16",
                                              blocksize=1024, callback=cb)
            self.rec_stream.start()
            self._recording = True
            self.btn_mic.config(bg=ERR_SOFT, fg=ERR, text=T("client.talk_release"))
            self.lbl_test.config(text=T("server.test_status", text=T("client.recording")), fg=ACCENT)
        except Exception as exc:
            self.lbl_test.config(text=T("client.mic_error", err=exc), fg=ERR)

    def _mic_up(self) -> None:
        if not self._recording:
            return
        self._recording = False
        self.btn_mic.config(bg=ACCENT_SOFT, fg=ACCENT, text=T("server.talk"))
        try:
            if self._rec_stream is not None:
                self._rec_stream.stop()
                self._rec_stream.close()
                self._rec_stream = None
        except Exception:
            pass
        pcm = np.concatenate(self._rec_frames).tobytes() if self._rec_frames else b""
        self._rec_frames = []
        if len(pcm) < 16000 // 4:
            self.lbl_test.config(text=T("client.record_short"), fg=MUTED)
            return
        self._run_test(pcm=pcm)

    def _run_test(self, text: str = "", pcm: bytes = b"") -> None:
        if self._busy:
            return
        self._busy = True
        self.lbl_test.config(text=T("server.test_status", text=T("client.processing")), fg=BUSY)
        url = f"http://127.0.0.1:{self.ports['http']}"
        threading.Thread(target=self._test_worker, args=(url, text, pcm), daemon=True).start()

    def _test_worker(self, url: str, text: str, pcm: bytes) -> None:
        import requests

        try:
            t0 = time.time()
            if text:
                resp = requests.post(f"{url}/api/v1/chat/text",
                                     json={"session_id": self.session_id, "text": text, "tts": True},
                                     timeout=180)
            else:
                resp = requests.post(f"{url}/api/v1/chat",
                                     params={"session_id": self.session_id, "sample_rate": 16000},
                                     data=pcm, headers={"Content-Type": "application/octet-stream"},
                                     timeout=180)
            resp.raise_for_status()
            body = resp.json()
            elapsed = time.time() - t0
            reply = body.get("reply", "")
            transcript = body.get("transcript", "")
            prefix = T("server.test_transcript", text=transcript) if transcript else ""
            self.events.put(("test_text", prefix + T("server.test_reply", reply=reply,
                                                     seconds=f"{elapsed:.2f}")))
            audio = (body.get("audio") or {}).get("data_b64")
            if audio:
                self._play_wav(base64.b64decode(audio))
        except Exception as exc:
            self.events.put(("test_text", f"{T('client.err_fail_title')}: {exc}"))
        finally:
            self._busy = False

    def _play_wav(self, wav: bytes) -> None:
        try:
            import sounddevice as sd

            with wave.open(io.BytesIO(wav), "rb") as wf:
                sr = wf.getframerate()
                data = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16)
            sd.play(data.astype(np.float32) / 32768.0, sr, blocking=False)
        except Exception as exc:
            self.events.put(("test_text", f"{T('client.err_fail_title')}: {exc}"))

    # ------------------------------------------------------------------ 日志/事件
    def _install_logging(self) -> None:
        root = logging.getLogger()
        root.setLevel(logging.INFO)
        handler = logging.Handler()
        handler.setFormatter(logging.Formatter("%(asctime)s  %(message)s", datefmt="%H:%M:%S"))
        handler.emit = lambda record: self.logs.put(handler.format(record))  # type: ignore[assignment]
        root.addHandler(handler)

        class _W:
            def __init__(self, put):  # noqa: ANN001
                self._put = put

            def write(self, text):  # noqa: ANN001
                text = (text or "").rstrip("\n")
                if text:
                    self._put(text)

            def flush(self):
                pass

            def isatty(self):
                return False

        writer = _W(self.logs.put)
        sys.stdout = writer
        sys.stderr = writer

    def _append_log(self, text: str) -> None:
        self.txt_log.insert("end", text + "\n")
        self.txt_log.see("end")

    def _clear_log(self) -> None:
        self.txt_log.delete("1.0", "end")

    def _pump(self) -> None:
        try:
            while True:
                self._append_log(self.logs.get_nowait())
        except queue.Empty:
            pass
        try:
            while True:
                kind, payload = self.events.get_nowait()
                if kind == "ready":
                    self._on_ready(payload)
                elif kind == "failed":
                    self._on_failed(payload)
                elif kind == "stopped":
                    self._on_stopped()
                elif kind == "test_text":
                    self.lbl_test.config(text=payload, fg=MUTED)
                elif kind == "tray_show":
                    self._restore_from_tray()
                elif kind == "tray_quit":
                    self._quit_from_tray()
        except queue.Empty:
            pass
        self.root.after(120, self._pump)

    def _show_help(self) -> None:
        win = tk.Toplevel(self.root)
        win.title(T("server.help_btn"))
        win.geometry("780x620")
        win.configure(bg=PAGE)
        box = tk.Text(win, bg=CARD, fg=TEXT, relief="flat", font=(FONT, 10), wrap="word",
                      padx=16, pady=14, highlightbackground=BORDER, highlightthickness=1)
        box.pack(fill="both", expand=True, padx=16, pady=16)
        box.insert("1.0", T("server.help_text"))
        box.configure(state="disabled")

    # ------------------------------------------------------------------ 外观
    def _change_theme(self) -> None:
        """切换明暗皮肤：写入 settings.json，并原地重建界面使其立即生效。"""
        theme = "dark" if self.cbo_theme.current() == 1 else "light"
        if theme == THEME:
            return
        save_theme("server", theme)
        self._rebuild()

    def _rebuild(self) -> None:
        """按当前偏好重建整个界面（tkinter 控件颜色创建后无法改，只能重建）。"""
        snap = self._snapshot()
        for child in self.root.winfo_children():
            child.destroy()
        sv_ttk.set_theme(apply_palette(load_theme("server")))
        self.root.configure(bg=PAGE)
        self._build(self._cfg_path)
        self._restore(snap)

    def _snapshot(self) -> dict:
        """记录用户当前填写的设置，重建后原样恢复。"""
        return {
            "cfg": self.cbo_cfg.get(),
            "http": self.var_http.get(), "tcp": self.var_tcp.get(), "udp": self.var_udp.get(),
            "ports": (self.sp_http.get(), self.sp_tcp.get(), self.sp_udp.get()),
            "host": self.ed_host.get(),
            "voice": self.cbo_voice.current(),
            "model": self.cbo_model.current(),
            "tts_model": self.cbo_tts_model.current(),
            "log": self.txt_log.get("1.0", "end-1c"),
        }

    def _restore(self, snap: dict) -> None:
        name = str(snap.get("cfg") or "")
        path = self._cfg_paths.get(name)
        if path:
            self.cbo_cfg.set(name)
            try:
                cfg = load_config(path)
            except Exception:
                cfg = None
            if cfg is not None:
                # 服务运行中 _apply_cfg 会跳过，这里直接按配置刷新人声/模型下拉
                self._cfg_model_path = cfg.llm.model_path
                self._load_voice_choices(cfg)
                self._load_model_choices(cfg.llm.model_path)
                self._load_tts_model_choices(cfg)
        self.var_http.set(bool(snap.get("http")))
        self.var_tcp.set(bool(snap.get("tcp")))
        self.var_udp.set(bool(snap.get("udp")))
        for widget, value in zip((self.sp_http, self.sp_tcp, self.sp_udp), snap.get("ports", ())):
            widget.set(str(value))
        self.ed_host.delete(0, "end")
        self.ed_host.insert(0, str(snap.get("host") or "0.0.0.0"))
        if self._voice_items:
            self.cbo_voice.current(min(max(int(snap.get("voice") or 0), 0), len(self._voice_items) - 1))
        if self._model_items:
            self.cbo_model.current(min(max(int(snap.get("model") or 0), 0), len(self._model_items) - 1))
        if self._tts_items:
            self.cbo_tts_model.current(
                min(max(int(snap.get("tts_model") or 0), 0), len(self._tts_items) - 1))

        # 服务状态恢复：运行中则回到「停止服务」样式，并回填最近一次就绪信息
        if self.worker is not None:
            self.btn_start.config(text=T("server.stop"), style="Accent.TButton")
            self._set_inputs(False)
            if self._last_ready:
                self._on_ready(self._last_ready)
            else:
                self.dot.config(fg=BUSY)
                self.lbl_state.config(text=T("server.loading_model"), fg=BUSY)

        log = str(snap.get("log") or "")
        if log:
            self.txt_log.delete("1.0", "end")
            self.txt_log.insert("end", log + "\n")
            self.txt_log.see("end")

    # ------------------------------------------------------------------ 托盘
    def _setup_tray(self) -> None:
        """最小化时缩到托盘区（pystray 不可用时退回普通最小化到任务栏）。"""
        try:
            import pystray  # noqa: F401
        except Exception:
            self._append_log(T("tray.unavailable"))
            return
        self.root.bind("<Unmap>", self._on_unmap)

    def _on_unmap(self, event) -> None:  # noqa: ANN001
        # 只有点最小化（图标化）才收进托盘；withdraw/deiconify 不触发
        if event.widget is self.root and self.root.state() == "iconic":
            self.root.after(1, self._minimize_to_tray)

    def _tray_image(self):  # noqa: ANN201
        from PIL import Image

        ico = ROOT / "assets" / "app.ico"
        if ico.exists():
            try:
                return Image.open(ico)
            except Exception:
                pass
        return Image.new("RGB", (64, 64), ACCENT)

    def _minimize_to_tray(self) -> None:
        if self._tray is None:
            try:
                import pystray
            except Exception:
                return
            menu = pystray.Menu(
                pystray.MenuItem(T("tray.show"),
                                 lambda *_a: self.events.put(("tray_show", None)), default=True),
                pystray.MenuItem(T("tray.quit"),
                                 lambda *_a: self.events.put(("tray_quit", None))),
            )
            self._tray = pystray.Icon("EchoLearnServer", self._tray_image(), T("server.title"), menu)
            try:
                self._tray.run_detached()          # 部分后端不支持，退回独立线程
            except Exception:
                threading.Thread(target=self._tray.run, daemon=True).start()
            if not self._tray_hint_shown:
                self._tray_hint_shown = True
                self._append_log(T("tray.hint"))
        self.root.withdraw()

    def _restore_from_tray(self) -> None:
        self._drop_tray()
        self.root.deiconify()
        self.root.state("normal")
        self.root.lift()
        self.root.focus_force()

    def _drop_tray(self) -> None:
        if self._tray is not None:
            try:
                self._tray.stop()
            except Exception:
                pass
            self._tray = None

    def _quit_from_tray(self) -> None:
        """托盘菜单「退出程序」：停服务并退出。"""
        self._drop_tray()
        if self.worker is not None:
            self.worker.stop()
            self.worker.join(timeout=15)
            self.worker = None
        self.root.destroy()

    def _on_close(self) -> None:
        if self.worker is not None:
            if not messagebox.askyesno(T("server.quit_title"), T("server.quit_confirm")):
                return
            self.worker.stop()
            self.worker.join(timeout=15)
        self._drop_tray()
        self.root.destroy()


# ---------------------------------------------------------------- 模型管理
class ModelDialog:
    """推荐模型列表：已下载的可直接选用，未下载的显示为灰色并可点「下载」。

    下载在后台线程进行（*.part 断点续传），进度经 queue 回到主线程刷新。
    """

    def __init__(self, parent: tk.Tk, on_change=None) -> None:  # noqa: ANN001
        self.on_change = on_change
        self.q: "queue.Queue" = queue.Queue()
        self.cancel = threading.Event()
        self.busy = False
        self.entries, self.endpoints = load_catalog()

        self.win = tk.Toplevel(parent)
        self.win.title(T("model.title"))
        self.win.geometry("900x560")
        self.win.minsize(820, 500)
        self.win.configure(bg=PAGE)
        self.win.transient(parent)
        self.win.protocol("WM_DELETE_WINDOW", self._close)

        head = tk.Frame(self.win, bg=PAGE)
        head.pack(fill="x", padx=18, pady=(16, 8))
        tk.Label(head, text=T("model.title"), bg=PAGE, fg=TEXT, font=(FONT, 13, "bold")).pack(side="left")
        tk.Label(head, text=T("model.dir_hint", dir=str(models_dir())), bg=PAGE, fg=MUTED,
                 font=(FONT, 9), anchor="e").pack(side="right")

        cols = ("name", "params", "quant", "size", "vram", "status")
        self.tree = ttk.Treeview(self.win, columns=cols, show="headings", height=11, selectmode="browse")
        for col, key, width, anchor in (
            ("name", "model.col_name", 330, "w"),
            ("params", "model.col_params", 80, "center"),
            ("quant", "model.col_quant", 90, "center"),
            ("size", "model.col_size", 90, "center"),
            ("vram", "model.col_vram", 90, "center"),
            ("status", "model.col_status", 120, "center"),
        ):
            self.tree.heading(col, text=T(key))
            self.tree.column(col, width=width, anchor=anchor)
        self.tree.tag_configure("missing", foreground=MUTED if THEME == "dark" else "#a3a9b7")   # 未下载：灰色
        self.tree.tag_configure("ready", foreground=TEXT)
        self.tree.tag_configure("active", foreground=ACCENT, background=ACCENT_SOFT)
        self.tree.pack(fill="both", expand=True, padx=18)
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self._sync())

        self.lbl_note = tk.Label(self.win, text="", bg=PAGE, fg=MUTED, font=(FONT, 9),
                                 anchor="w", justify="left", wraplength=840)
        self.lbl_note.pack(fill="x", padx=18, pady=(10, 0))

        bar = tk.Frame(self.win, bg=PAGE)
        bar.pack(fill="x", padx=18, pady=(8, 0))
        self.pbar = ttk.Progressbar(bar, mode="determinate", maximum=100)
        self.pbar.pack(side="left", fill="x", expand=True)
        self.lbl_prog = tk.Label(bar, text="", bg=PAGE, fg=MUTED, font=(FONT, 9), width=34, anchor="w")
        self.lbl_prog.pack(side="left", padx=(10, 0))

        btns = tk.Frame(self.win, bg=PAGE)
        btns.pack(fill="x", padx=18, pady=14)
        self.btn_dl = ttk.Button(btns, text=T("model.download"), command=self._download)
        self.btn_dl.pack(side="left")
        self.btn_cancel = ttk.Button(btns, text=T("model.cancel"), command=self._cancel, state="disabled")
        self.btn_cancel.pack(side="left", padx=(8, 0))
        self.btn_use = ttk.Button(btns, text=T("model.use"), style="Accent.TButton", command=self._use)
        self.btn_use.pack(side="right")
        ttk.Button(btns, text=T("common.close"), command=self._close).pack(side="right", padx=(0, 8))

        self._refresh()
        self.win.after(150, self._pump)

    # ------------------------------------------------------------------ 列表
    def _refresh(self) -> None:
        self.tree.delete(*self.tree.get_children())
        if not self.entries:
            self.tree.insert("", "end", values=(T("model.no_catalog"), "", "", "", "", ""))
            self._sync()
            return
        active = active_model_path()
        for entry in self.entries:
            path = local_model_path(entry)
            if path and path == active:
                tag, status = "active", T("model.active")
            elif path:
                tag, status = "ready", T("model.ready")
            else:
                tag, status = "missing", T("model.missing")
            size = f"{entry.size_gb:.2f} GB" if entry.size_gb else ""
            vram = f"{entry.min_vram:g} GB" if entry.min_vram else ""
            self.tree.insert("", "end", iid=entry.id,
                             values=(entry.name, entry.params, entry.quant, size, vram, status),
                             tags=(tag,))
        target = active_model_id() or self.entries[0].id
        if self.tree.exists(target):
            self.tree.selection_set(target)
            self.tree.see(target)
        self._sync()

    def _selected(self) -> "ModelEntry | None":
        sel = self.tree.selection()
        if not sel:
            return None
        return next((e for e in self.entries if e.id == sel[0]), None)

    def _sync(self) -> None:
        entry = self._selected()
        ready = bool(entry and is_downloaded(entry))
        self.lbl_note.config(text=entry.note if entry else "")
        self.btn_dl.config(state="normal" if (entry and not ready and not self.busy) else "disabled")
        self.btn_use.config(state="normal" if (ready and not self.busy) else "disabled")

    # ------------------------------------------------------------------ 下载
    def _download(self) -> None:
        entry = self._selected()
        if entry is None or self.busy or is_downloaded(entry):
            return
        self.busy = True
        self.cancel.clear()
        self.btn_dl.config(state="disabled")
        self.btn_use.config(state="disabled")
        self.btn_cancel.config(state="normal")
        self.lbl_prog.config(text=T("model.downloading", name=entry.name, pct=0), fg=MUTED)
        self.pbar.config(value=0)
        threading.Thread(target=self._worker, args=(entry,), daemon=True).start()

    def _cancel(self) -> None:
        if self.busy:
            self.cancel.set()
            self.lbl_prog.config(text=T("model.cancelling"), fg=BUSY)

    def _worker(self, entry: ModelEntry) -> None:
        def progress(name: str, done: int, total: int) -> None:
            self.q.put(("progress", name, done, total))

        try:
            download_model(entry, progress, self.cancel, self.endpoints)
        except DownloadCancelled:
            self.q.put(("cancelled", "", 0, 0))
        except Exception as exc:  # 网络中断、403、磁盘满等
            self.q.put(("error", str(exc), 0, 0))
        else:
            self.q.put(("done", entry.name, 0, 0))

    def _finish(self) -> None:
        self.busy = False
        self.btn_cancel.config(state="disabled")
        self._refresh()
        if self.on_change is not None:
            self.on_change()

    def _use(self) -> None:
        entry = self._selected()
        if entry is None or not is_downloaded(entry):
            return
        set_active_model(entry)
        self.lbl_prog.config(text=T("model.restart_hint"), fg=OK)
        self._refresh()
        if self.on_change is not None:
            self.on_change()

    def _pump(self) -> None:
        if not self.win.winfo_exists():  # 窗口已关闭：停止轮询，避免 after 回调报错
            return
        try:
            while True:
                kind, name, done, total = self.q.get_nowait()
                if kind == "progress":
                    pct = int(done * 100 / total) if total else 0
                    self.pbar.config(value=pct)
                    self.lbl_prog.config(
                        text=T("model.downloading", name=Path(name).name, pct=pct), fg=MUTED)
                elif kind == "done":
                    self.pbar.config(value=100)
                    self.lbl_prog.config(text=T("model.download_done", name=name), fg=OK)
                    self._finish()
                elif kind == "cancelled":
                    self.lbl_prog.config(text=T("model.download_cancelled"), fg=BUSY)
                    self._finish()
                else:
                    self.lbl_prog.config(text=T("model.download_failed", err=name), fg=ERR)
                    self._finish()
        except queue.Empty:
            pass
        self.win.after(150, self._pump)

    def _close(self) -> None:
        if self.busy:
            if not messagebox.askyesno(T("model.title"), T("model.confirm_close")):
                return
            self.cancel.set()
        self.win.destroy()


def main() -> None:
    cfg_path = None
    autostart = True  # 默认：打开界面就启动服务（加 --no-autostart 可改为手动启动）
    argv = sys.argv[1:]
    for i, a in enumerate(argv):
        if a == "--no-autostart":
            autostart = False
        elif a == "--config" and i + 1 < len(argv):
            cfg_path = argv[i + 1]
        elif a.startswith("--config="):
            cfg_path = a.split("=", 1)[1]

    root = tk.Tk()
    sv_ttk.set_theme(THEME)
    try:
        icon_png = ROOT / "assets" / "logo.png"
        icon_ico = ROOT / "assets" / "app.ico"
        if icon_png.exists():
            _img = tk.PhotoImage(file=str(icon_png))
            root.iconphoto(True, _img)
            root._icon_img = _img
        if icon_ico.exists():
            root.iconbitmap(str(icon_ico))
    except Exception:
        pass
    win = ServerWindow(root, cfg_path)
    if autostart:
        root.after(600, win._start)
    root.mainloop()


if __name__ == "__main__":
    main()