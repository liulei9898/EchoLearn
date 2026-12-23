"""EchoLearn 回声学堂 · 语音对话客户端（PyQt5）。

功能：按住说话 / 发送音频文件 / 文本对话，HTTP、TCP、UDP 三种连接方式，
      自动播放回复语音，显示识别结果与耗时。
"""
from __future__ import annotations

import io
import queue
import string
import sys
import time
import uuid
import wave
from pathlib import Path

import numpy as np
import sounddevice as sd
import soundfile as sf
from PyQt5.QtCore import QEvent, QThread, QTimer, Qt, pyqtSignal
from PyQt5.QtGui import QFont, QIcon, QPixmap
from PyQt5.QtWidgets import (
    QAction,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QStyle,
    QSystemTrayIcon,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

# 允许直接以脚本方式运行（python client/client_qt.py），也可被 PyInstaller 打包
ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))
from client.transports import ChatReply, make_transport  # noqa: E402
from client.help_dialog import HelpDialog  # noqa: E402
from shared.i18n import LANGS, T, current_lang, save_lang, set_lang  # noqa: E402
from shared.theme import load_theme, save_theme  # noqa: E402


def _asset_dir() -> Path:
    """开发态用项目 assets；打包后优先 exe 同目录 assets，其次用内部临时解压目录。"""
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        if (exe_dir / "assets").exists():
            return exe_dir / "assets"
        return Path(getattr(sys, "_MEIPASS", str(exe_dir))) / "assets"
    return ROOT_DIR / "assets"


ASSET_DIR = _asset_dir()
ICON_ICO = ASSET_DIR / "app.ico"
ICON_PNG = ASSET_DIR / "logo.png"

DEFAULT_PORTS = {"HTTP": 8000, "TCP": 8001, "UDP": 8002}
SAMPLE_RATE = 16000

# ---------------- 视觉规范：明暗两套色板（浅色专业风 / 深色夜间风）
# 界面 QSS 与聊天记录 HTML 里的颜色全部取自这里，切换皮肤时只换色板 + 重建界面。
PALETTES = {
    "light": {
        "bg": "#f3f5f9",              # 页面底色
        "card": "#ffffff",            # 卡片底色
        "border": "#e2e6ee",          # 描边
        "text": "#1b2130",            # 主文字
        "heading": "#131a28",         # 标题
        "subtle": "#6b7385",          # 次要文字
        "muted": "#6b7385",           # 状态文字
        "input_bg": "#ffffff",        # 输入框底
        "input_fg": "#1b2130",        # 输入框文字
        "input_border": "#d7dce6",
        "input_hover": "#b9c2d2",
        "accent": "#2563eb",          # 强调蓝
        "accent_dark": "#1d4ed8",
        "accent_hover": "#3b82f6",
        "accent_hover_dark": "#2563eb",
        "sel_bg": "#dbe7ff",          # 下拉选中底色
        "sel_fg": "#1b2130",
        "btn_bg": "#ffffff",
        "btn_border": "#d7dce6",
        "btn_hover": "#f0f4fb",
        "btn_press": "#e6ecf7",
        "disabled": "#a8b0be",
        "chat_bg": "#ffffff",         # 聊天区底色
        "ok": "#18a058",
        "busy": "#d97706",
        "err": "#d93026",
        "err_dark": "#b3271e",
        "offline": "#6b7385",
        "bubble_user_bg": "#2563eb",
        "bubble_user_fg": "#ffffff",
        "bubble_bot_bg": "#eef2f9",
        "bubble_bot_fg": "#1b2130",
        "bubble_bot_border": "#e4e9f2",
        "meta_fg": "#6b7385",
    },
    "dark": {
        "bg": "#0f1115",
        "card": "#171a21",
        "border": "#232833",
        "text": "#c9d1de",
        "heading": "#eef2f9",
        "subtle": "#6b7484",
        "muted": "#8b95a7",
        "input_bg": "#10131a",
        "input_fg": "#dbe3ef",
        "input_border": "#2a3040",
        "input_hover": "#3a4a63",
        "accent": "#4f8cff",
        "accent_dark": "#2f6ae0",
        "accent_hover": "#5f98ff",
        "accent_hover_dark": "#3a76ea",
        "sel_bg": "#2b3a5c",
        "sel_fg": "#dbe3ef",
        "btn_bg": "#1e2430",
        "btn_border": "#2c3444",
        "btn_hover": "#263041",
        "btn_press": "#1a2130",
        "disabled": "#58606e",
        "chat_bg": "#12151b",
        "ok": "#3ddc97",
        "busy": "#f0b429",
        "err": "#e05a5a",
        "err_dark": "#c13c3c",
        "offline": "#6b7484",
        "bubble_user_bg": "#2f6ae0",
        "bubble_user_fg": "#ffffff",
        "bubble_bot_bg": "#1f2530",
        "bubble_bot_fg": "#dbe3ef",
        "bubble_bot_border": "#1f2530",
        "meta_fg": "#5d6675",
    },
}

# 当前生效的皮肤与色板（切换皮肤时先刷新这里，再重建界面）
THEME = "dark"
PAL = PALETTES[THEME]


def apply_theme(theme: str) -> str:
    """切换当前色板（需重建界面才能作用到已创建的控件与已上屏的消息）。"""
    global THEME, PAL
    THEME = theme if theme in PALETTES else "dark"
    PAL = PALETTES[THEME]
    return THEME


apply_theme(load_theme("client"))

# QSS 模板：占位符由色板填充。QSS 里花括号极多，必须用 string.Template 而非 str.format。
QSS_TEMPLATE = string.Template(
    """
* { font-family: "Microsoft YaHei UI", "Microsoft YaHei", sans-serif; }
QMainWindow, QWidget#Root { background: $bg; }
QDialog { background: $bg; }
QLabel { color: $text; font-size: 13px; }
QLabel#Title { color: $heading; font-size: 19px; font-weight: 700; }
QLabel#SubTitle { color: $subtle; font-size: 12px; }
QLabel#Status { color: $muted; font-size: 12px; }
QFrame#Card {
    background: $card; border: 1px solid $border; border-radius: 12px;
}
QComboBox, QSpinBox, QLineEdit, QPlainTextEdit {
    background: $input_bg; color: $input_fg; border: 1px solid $input_border;
    border-radius: 8px; padding: 6px 10px; min-height: 22px; font-size: 13px;
}
QComboBox:hover, QSpinBox:hover, QLineEdit:hover, QPlainTextEdit:hover { border-color: $input_hover; }
QComboBox:focus, QSpinBox:focus, QLineEdit:focus, QPlainTextEdit:focus { border-color: $accent; }
QComboBox::drop-down { border: none; width: 18px; }
QComboBox QAbstractItemView {
    background: $card; color: $input_fg; border: 1px solid $input_border;
    selection-background-color: $sel_bg; selection-color: $sel_fg; outline: none;
}
QPushButton {
    background: $btn_bg; color: $input_fg; border: 1px solid $btn_border;
    border-radius: 8px; padding: 7px 14px; font-size: 13px;
}
QPushButton:hover { background: $btn_hover; border-color: $input_hover; }
QPushButton:pressed { background: $btn_press; }
QPushButton:disabled { color: $disabled; border-color: $border; }
QPushButton#Talk {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 $accent, stop:1 $accent_dark);
    color: #ffffff; border: none; border-radius: 12px;
    font-size: 18px; font-weight: 700; padding: 16px 12px;
}
QPushButton#Talk:hover {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 $accent_hover, stop:1 $accent_hover_dark);
}
QPushButton#Talk:pressed, QPushButton#Talk[recording="true"] {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 $err, stop:1 $err_dark);
}
QTextBrowser {
    background: $chat_bg; color: $text; border: 1px solid $border; border-radius: 12px;
    padding: 10px; font-size: 14px;
}
QProgressBar {
    background: $chat_bg; border: 1px solid $border; border-radius: 6px;
    height: 10px; text-align: center; color: transparent;
}
QProgressBar::chunk {
    border-radius: 5px;
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 $ok, stop:1 $accent);
}
QCheckBox { color: $text; font-size: 13px; spacing: 6px; }
QCheckBox::indicator {
    width: 16px; height: 16px; border-radius: 4px;
    border: 1px solid $input_hover; background: $input_bg;
}
QCheckBox::indicator:checked { background: $accent; border-color: $accent; }
"""
)


def build_qss(theme: str = "") -> str:
    """按色板生成界面样式（theme 为空时用当前皮肤）。"""
    return QSS_TEMPLATE.substitute(PALETTES.get(theme or THEME, PAL))


class Recorder:
    """麦克风录音（16k 单声道 PCM16）。"""

    def __init__(self) -> None:
        self._stream: sd.InputStream | None = None
        self._frames: list[np.ndarray] = []
        self.level = 0.0

    def start(self, device: int | None) -> None:
        if self._stream is not None:  # 上一次录音未正常结束（例如连按两次），先释放设备
            self.stop()
        self._frames = []

        def _cb(indata, frames, time_info, status):  # noqa: ANN001
            self._frames.append(indata.copy())
            self.level = float(np.sqrt(np.mean(np.square(indata.astype(np.float32)))))

        self._stream = sd.InputStream(
            samplerate=SAMPLE_RATE,
            channels=1,
            dtype="int16",
            blocksize=1024,
            device=device,
            callback=_cb,
        )
        self._stream.start()

    def stop(self) -> bytes:
        if self._stream is not None:
            self._stream.stop()
            self._stream.close()
            self._stream = None
        if not self._frames:
            return b""
        return np.concatenate(self._frames).tobytes()


class AudioPlayer:
    """流式播放：先攒够一小段（预缓冲）再开始播。

    服务端按句合成推送，网络与合成节奏会有抖动；若收到第一片就立刻播放，
    声卡缓冲区很容易取空，听起来就是“断断续续”。预缓冲 0.8 秒可消除这种卡顿。
    """

    PREBUFFER_SECONDS = 0.8

    def __init__(self) -> None:
        self._q: "queue.Queue[np.ndarray]" = queue.Queue()
        self._stream: sd.OutputStream | None = None
        self._sr = 0
        self._done = False
        self._started = False
        self._pre = 0  # 预缓冲阶段的采样数

    def _open(self) -> None:
        self._started = True
        self._stream = sd.OutputStream(
            samplerate=self._sr, channels=1, dtype="float32", blocksize=1024, callback=self._callback
        )
        self._stream.start()

    def _callback(self, outdata, frames, time_info, status):  # noqa: ANN001
        outdata.fill(0.0)
        offset = 0
        while offset < frames:
            try:
                data = self._q.get_nowait()
            except queue.Empty:
                break
            take = min(len(data), frames - offset)
            outdata[offset : offset + take, 0] = data[:take]
            offset += take
            if take < len(data):
                self._q.put(data[take:])
                break
        if offset == 0 and self._done:
            raise sd.CallbackStop

    def feed(self, pcm16: bytes, sample_rate: int) -> None:
        if self._sr and self._sr != sample_rate:
            self.stop()
        self._sr = sample_rate
        data = np.frombuffer(pcm16, dtype=np.int16).astype(np.float32) / 32768.0
        self._q.put(data)
        if not self._started:
            self._pre += len(data)
            if self._done or self._pre >= int(self.PREBUFFER_SECONDS * sample_rate):
                self._open()

    def finish(self) -> None:
        self._done = True
        # 语音很短、没攒够预缓冲时，直接开始放，避免整段被丢掉
        if not self._started and self._sr:
            self._open()

    def stop(self) -> None:
        if self._stream is not None:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception:
                pass
            self._stream = None
        while not self._q.empty():
            self._q.get_nowait()
        self._done = False
        self._started = False
        self._pre = 0
        self._sr = 0


class Worker(QThread):
    """网络请求线程（流式接收音频），避免阻塞界面。"""

    done = pyqtSignal(object)
    failed = pyqtSignal(str)
    transcript = pyqtSignal(str)
    reply_text = pyqtSignal(str)
    audio_chunk = pyqtSignal(bytes, int)
    sentence = pyqtSignal(str, int, int)

    def __init__(self, protocol: str, host: str, port: int, session_id: str,
                 audio: bytes = b"", text: str = "", ping: bool = False, voice: str = ""):
        super().__init__()
        self.protocol, self.host, self.port = protocol, host, port
        self.session_id, self.audio, self.text, self.ping = session_id, audio, text, ping
        self.voice = voice
        self.transport = None

    def run(self) -> None:
        try:
            self.transport = make_transport(self.protocol, self.host, self.port)
            if self.ping:
                self.done.emit(self.transport.ping())
                return
            self.done.emit(
                self.transport.chat_stream(
                    self.session_id,
                    pcm16=self.audio or None,
                    text=self.text or None,
                    on_transcript=self.transcript.emit,
                    on_reply=self.reply_text.emit,
                    on_audio=self.audio_chunk.emit,
                    voice=self.voice or None,
                    on_sentence=self.sentence.emit,
                )
            )
        except Exception as exc:  # 网络/服务端异常统一提示
            self.failed.emit(str(exc))
        finally:  # 用完即关，避免每次对话都泄漏一个连接
            transport = self.transport
            self.transport = None
            if transport is not None and hasattr(transport, "close"):
                try:
                    transport.close()
                except Exception:
                    pass


class TtsWorker(QThread):
    """文本转语音线程：stream=True 时边合成边把音频回调给播放器。"""

    done = pyqtSignal(object)
    failed = pyqtSignal(str)
    audio_chunk = pyqtSignal(bytes, int)

    def __init__(self, protocol: str, host: str, port: int, text: str, stream: bool = False,
                 voice: str = ""):
        super().__init__()
        self.protocol, self.host, self.port = protocol, host, port
        self.text, self.stream, self.voice = text, stream, voice

    def run(self) -> None:
        transport = None
        try:
            transport = make_transport(self.protocol, self.host, self.port)
            on_audio = self.audio_chunk.emit if self.stream else None
            self.done.emit(transport.tts(self.text, on_audio=on_audio, voice=self.voice or None))
        except Exception as exc:
            self.failed.emit(str(exc))
        finally:
            if transport is not None and hasattr(transport, "close"):
                try:
                    transport.close()
                except Exception:
                    pass


class VoicesWorker(QThread):
    """拉取服务端可用人声列表。"""

    done = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, protocol: str, host: str, port: int):
        super().__init__()
        self.protocol, self.host, self.port = protocol, host, port

    def run(self) -> None:
        transport = None
        try:
            transport = make_transport(self.protocol, self.host, self.port)
            self.done.emit(transport.voices())
        except Exception as exc:
            self.failed.emit(str(exc))
        finally:
            if transport is not None and hasattr(transport, "close"):
                try:
                    transport.close()
                except Exception:
                    pass


class ModelsWorker(QThread):
    """拉取服务端可用模型清单（对话模型 + 语音模型）。"""

    done = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, protocol: str, host: str, port: int):
        super().__init__()
        self.protocol, self.host, self.port = protocol, host, port

    def run(self) -> None:
        transport = None
        try:
            transport = make_transport(self.protocol, self.host, self.port)
            self.done.emit(transport.models())
        except Exception as exc:
            self.failed.emit(str(exc))
        finally:
            if transport is not None and hasattr(transport, "close"):
                try:
                    transport.close()
                except Exception:
                    pass


class ApplyModelWorker(QThread):
    """切换服务端模型（大模型要重新载入，放后台线程避免界面卡住）。"""

    done = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, protocol: str, host: str, port: int, kind: str, value: str, name: str = ""):
        super().__init__()
        self.protocol, self.host, self.port = protocol, host, port
        self.kind, self.value, self.name = kind, value, name

    def run(self) -> None:
        transport = None
        try:
            transport = make_transport(self.protocol, self.host, self.port)
            result = transport.apply_model(self.kind, self.value)
            if not isinstance(result, dict) or result.get("status") == "error":
                message = (result or {}).get("error") if isinstance(result, dict) else ""
                self.failed.emit(str(message or "切换模型失败"))
                return
            self.done.emit({"kind": self.kind, "value": self.value,
                            "name": self.name or self.value, "result": result})
        except Exception as exc:
            self.failed.emit(str(exc))
        finally:
            if transport is not None and hasattr(transport, "close"):
                try:
                    transport.close()
                except Exception:
                    pass


class TtsDialog(QDialog):
    """文本转语音导出：输入文字 -> 服务端合成 -> 试听 / 保存 WAV。"""

    def __init__(self, protocol: str, host: str, port: int, parent=None,
                 voices: list | None = None, current: str = ""):
        super().__init__(parent)
        self.setWindowTitle(T("tts.title"))
        self.resize(660, 560)
        self.protocol, self.host, self.port = protocol, host, port
        self._voices = list(voices or [])
        self._current = current
        self.player = AudioPlayer()
        self.worker: TtsWorker | None = None
        self.wav = b""
        self._save_after = False
        self._stream = False
        self._build_ui()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(18, 16, 18, 14)
        outer.setSpacing(10)

        title = QLabel(T("tts.title"))
        title.setObjectName("Title")
        outer.addWidget(title)
        tip = QLabel(T("tts.info", proto=self.protocol.upper(), host=self.host, port=self.port))
        tip.setObjectName("SubTitle")
        outer.addWidget(tip)

        voice_row = QHBoxLayout()
        voice_row.addWidget(QLabel(T("client.voice")))
        self.voice_combo = QComboBox()
        self.voice_combo.setMinimumWidth(220)
        for vid, vname in self._voices or [("", T("client.voice_default"))]:
            self.voice_combo.addItem(vname, vid)
        idx = self.voice_combo.findData(self._current)
        if idx >= 0:
            self.voice_combo.setCurrentIndex(idx)
        voice_row.addWidget(self.voice_combo, 1)
        outer.addLayout(voice_row)

        self.text_edit = QPlainTextEdit()
        self.text_edit.setPlaceholderText(T("tts.placeholder"))
        self.text_edit.setFont(QFont("Microsoft YaHei UI", 11))
        self.text_edit.textChanged.connect(self._update_count)
        outer.addWidget(self.text_edit, 1)

        self.count_label = QLabel(T("tts.chars", n=0))
        self.count_label.setObjectName("Status")
        outer.addWidget(self.count_label)

        row = QHBoxLayout()
        self.btn_preview = QPushButton(T("tts.preview"))
        self.btn_preview.setIcon(self.style().standardIcon(QStyle.SP_MediaPlay))
        self.btn_preview.clicked.connect(self._on_preview)
        self.btn_export = QPushButton(T("tts.export"))
        self.btn_export.setIcon(self.style().standardIcon(QStyle.SP_DialogSaveButton))
        self.btn_export.clicked.connect(self._on_export)
        self.btn_stop = QPushButton(T("tts.stop"))
        self.btn_stop.setIcon(self.style().standardIcon(QStyle.SP_MediaStop))
        self.btn_stop.clicked.connect(self._on_stop)
        btn_close = QPushButton(T("common.close"))
        btn_close.clicked.connect(self.close)
        row.addWidget(self.btn_preview)
        row.addWidget(self.btn_export)
        row.addWidget(self.btn_stop)
        row.addStretch(1)
        row.addWidget(btn_close)
        outer.addLayout(row)

        self.status = QLabel(T("common.ready"))
        self.status.setObjectName("Status")
        outer.addWidget(self.status)

    # ------------------------------------------------------------------ 交互
    def _update_count(self) -> None:
        self.count_label.setText(T("tts.chars", n=len(self.text_edit.toPlainText().strip())))

    def _set_busy(self, busy: bool) -> None:
        self.btn_preview.setEnabled(not busy)
        self.btn_export.setEnabled(not busy)
        self.text_edit.setEnabled(not busy)

    def _on_preview(self) -> None:
        self._start(stream=True, save_after=False)

    def _on_export(self) -> None:
        self._start(stream=False, save_after=True)

    def _start(self, stream: bool, save_after: bool) -> None:
        text = self.text_edit.toPlainText().strip()
        if not text:
            QMessageBox.information(self, T("common.hint"), T("tts.need_text"))
            return
        if self.worker is not None and self.worker.isRunning():
            return
        self._stream, self._save_after = stream, save_after
        self.wav = b""
        self.player.stop()
        self._set_busy(True)
        self.status.setText(T("tts.synth_play") if stream else T("tts.synth_wait"))
        self.worker = TtsWorker(self.protocol, self.host, self.port, text, stream=stream,
                                voice=self.voice_combo.currentData() or "")
        self.worker.audio_chunk.connect(self._on_audio)
        self.worker.done.connect(self._on_done)
        self.worker.failed.connect(self._on_failed)
        self.worker.start()

    def _on_audio(self, pcm: bytes, sample_rate: int) -> None:
        self.player.feed(pcm, sample_rate)

    def _on_done(self, reply: object) -> None:
        self._set_busy(False)
        if self._stream:
            self.player.finish()
        if isinstance(reply, ChatReply):
            self.wav = reply.wav
        dur = 0.0
        if self.wav:
            try:
                with wave.open(io.BytesIO(self.wav), "rb") as wf:
                    dur = wf.getnframes() / float(wf.getframerate() or 1)
            except Exception:
                dur = 0.0
        info = T("tts.result", dur=f"{dur:.1f}", kb=f"{len(self.wav) / 1024:.0f}")
        timings = getattr(reply, "timings", None) or {}
        cost = timings.get("tts") or timings.get("total")
        if isinstance(cost, (int, float)):
            info += T("tts.cost", cost=f"{cost:.2f}")
        self.status.setText(info)
        if self._save_after and self.wav:
            self._save_wav()

    def _on_failed(self, message: str) -> None:
        self._set_busy(False)
        self.player.stop()
        self.status.setText(T("tts.failed"))
        QMessageBox.warning(self, T("tts.failed"), message)

    def _on_stop(self) -> None:
        self.player.stop()
        self.status.setText(T("tts.stopped"))

    def _save_wav(self) -> None:
        default = str(Path.home() / f"tts_{time.strftime('%Y%m%d_%H%M%S')}.wav")
        path, _ = QFileDialog.getSaveFileName(self, T("tts.save_dialog"), default, T("tts.save_filter"))
        if not path:
            return
        try:
            Path(path).write_bytes(self.wav)
        except Exception as exc:
            QMessageBox.warning(self, T("tts.save_failed"), str(exc))
            return
        self.status.setText(T("tts.saved", path=path))

    def closeEvent(self, event) -> None:  # noqa: N802
        self.player.stop()
        super().closeEvent(event)


class MainWindow(QMainWindow):
    # 当前窗口的强引用：语言切换会重建窗口，没有它新窗口会被 Python 回收掉
    current: "MainWindow | None" = None

    def __init__(self) -> None:
        super().__init__()
        MainWindow.current = self
        self.setWindowTitle(T("client.title"))
        self.resize(880, 720)
        self.session_id = f"gui-{uuid.uuid4().hex[:8]}"
        self.recorder = Recorder()
        self.player = AudioPlayer()
        self.worker: Worker | None = None
        self.busy = False
        self._expect_transcript = False
        self._stream_audio = True
        self._full_play = False
        self._req_t0 = 0.0
        self._first_audio_at = 0.0
        self._bot_streamed = False
        self._voices_busy = False
        self.voices_worker: VoicesWorker | None = None
        self._models_busy = False
        self.models_worker: ModelsWorker | None = None
        self.apply_worker: ApplyModelWorker | None = None
        self._applying = False
        self._llm_items: list = []   # 对话模型清单（服务端返回）
        self._tts_items: list = []   # 语音模型清单（CosyVoice2 / Piper）
        self._build_ui()
        self._refresh_devices()
        self._update_port()
        self._append_system(T("client.session_created", sid=self.session_id))
        QTimer.singleShot(800, self._fetch_voices)
        QTimer.singleShot(900, self._fetch_models)

        self.level_timer = QTimer(self)
        self.level_timer.setInterval(60)
        self.level_timer.timeout.connect(self._update_level)
        self.level_timer.start()

        self._init_tray()

    # ------------------------------------------------------------------ 托盘
    def _init_tray(self) -> None:
        """最小化时收进系统托盘，托盘菜单可恢复或退出。"""
        self._tray_hinted = False
        self.tray = QSystemTrayIcon(QIcon(str(ICON_ICO)), self)
        self.tray.setToolTip(T("app.name"))
        menu = QMenu(self)
        act_show = QAction(T("client.tray_show"), self)
        act_show.triggered.connect(self._restore_from_tray)
        act_quit = QAction(T("client.tray_quit"), self)
        act_quit.triggered.connect(self.close)
        menu.addAction(act_show)
        menu.addSeparator()
        menu.addAction(act_quit)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._on_tray_activated)
        self.tray.show()

    def _on_tray_activated(self, reason) -> None:
        if reason in (QSystemTrayIcon.DoubleClick, QSystemTrayIcon.Trigger):
            self._restore_from_tray()

    def _restore_from_tray(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def changeEvent(self, event) -> None:  # noqa: N802
        # 最小化 -> 隐藏到托盘（延迟执行，避免改变窗口状态时重入）
        if event.type() == QEvent.WindowStateChange and self.isMinimized():
            QTimer.singleShot(0, self.hide)
            if not self._tray_hinted:
                self._tray_hinted = True
                self.tray.showMessage(
                    T("app.name"), T("client.tray_msg"),
                    QSystemTrayIcon.Information, 3000,
                )
        super().changeEvent(event)

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        root = QWidget()
        root.setObjectName("Root")
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(18, 16, 18, 14)
        outer.setSpacing(12)

        # 标题
        head = QHBoxLayout()
        logo_label = QLabel()
        if ICON_PNG.exists():
            pix = QPixmap(str(ICON_PNG)).scaled(
                44, 44, Qt.KeepAspectRatio, Qt.SmoothTransformation
            )
            logo_label.setPixmap(pix)
        logo_label.setFixedSize(46, 46)
        head.addWidget(logo_label)

        title_box = QVBoxLayout()
        title = QLabel(T("app.name"))
        title.setObjectName("Title")
        self.subtitle = QLabel(T("client.subtitle"))
        self.subtitle.setObjectName("SubTitle")
        title_box.addWidget(title)
        title_box.addWidget(self.subtitle)
        head.addLayout(title_box)
        head.addStretch(1)
        self.status_dot = QLabel(T("client.status_unconnected"))
        self.status_dot.setStyleSheet(self._dot_style("offline"))
        head.addWidget(self.status_dot)

        self.btn_help = QPushButton(T("client.help"))
        self.btn_help.setIcon(self.style().standardIcon(QStyle.SP_DialogHelpButton))
        self.btn_help.setToolTip(T("client.help_tip"))
        self.btn_help.clicked.connect(self._show_help)
        head.addWidget(self.btn_help)

        self.btn_tts = QPushButton(T("client.tts"))
        self.btn_tts.setIcon(self.style().standardIcon(QStyle.SP_DialogSaveButton))
        self.btn_tts.setToolTip(T("client.tts_tip"))
        self.btn_tts.clicked.connect(self._show_tts)
        head.addWidget(self.btn_tts)

        # 界面语言（切换后自动重启客户端生效）
        self.lang_combo = QComboBox()
        self.lang_combo.setToolTip(T("common.language"))
        for code, name in LANGS:
            self.lang_combo.addItem(name, code)
        idx = self.lang_combo.findData(current_lang())
        if idx >= 0:
            self.lang_combo.setCurrentIndex(idx)
        self.lang_combo.currentIndexChanged.connect(self._change_lang)
        head.addWidget(self.lang_combo)

        # 明暗皮肤（切换后原地重建界面即时生效，无需重启）
        self.theme_combo = QComboBox()
        self.theme_combo.setToolTip(T("theme.label"))
        for value, key in (("light", "theme.light"), ("dark", "theme.dark")):
            self.theme_combo.addItem(T(key), value)
        theme_idx = self.theme_combo.findData(THEME)
        if theme_idx >= 0:
            self.theme_combo.setCurrentIndex(theme_idx)
        self.theme_combo.currentIndexChanged.connect(self._change_theme)
        head.addWidget(self.theme_combo)
        outer.addLayout(head)

        # 连接设置卡片
        card = QFrame()
        card.setObjectName("Card")
        grid = QGridLayout(card)
        grid.setContentsMargins(14, 12, 14, 12)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(6)

        self.proto_combo = QComboBox()
        self.proto_combo.addItems(["HTTP", "TCP", "UDP"])
        self.proto_combo.currentTextChanged.connect(self._update_port)
        # 换协议 / 地址 / 端口后重新拉模型与人声清单（服务端可能不是同一台）
        self.proto_combo.currentTextChanged.connect(lambda _t: QTimer.singleShot(30, self._fetch_models))

        self.host_edit = QLineEdit("127.0.0.1")
        self.port_spin = QSpinBox()
        self.port_spin.setRange(1, 65535)
        self.host_edit.editingFinished.connect(self._fetch_models)
        self.port_spin.editingFinished.connect(self._fetch_models)

        self.device_combo = QComboBox()
        self.device_combo.setMinimumWidth(220)

        self.btn_test = QPushButton(T("client.test"))
        self.btn_test.setIcon(self.style().standardIcon(QStyle.SP_BrowserReload))
        self.btn_test.clicked.connect(self._on_test)
        self.btn_device = QPushButton(T("client.device_refresh"))
        self.btn_device.setIcon(self.style().standardIcon(QStyle.SP_BrowserReload))
        self.btn_device.clicked.connect(self._refresh_devices)

        grid.addWidget(QLabel(T("client.protocol")), 0, 0)
        grid.addWidget(QLabel(T("client.host")), 0, 2)
        grid.addWidget(self.proto_combo, 0, 1)
        grid.addWidget(self.host_edit, 0, 3)
        grid.addWidget(self.btn_test, 0, 4)
        grid.addWidget(QLabel(T("client.port")), 1, 0)
        grid.addWidget(QLabel(T("client.device")), 1, 2)
        grid.addWidget(self.port_spin, 1, 1)
        grid.addWidget(self.device_combo, 1, 3)
        grid.addWidget(self.btn_device, 1, 4)

        self.voice_combo = QComboBox()
        self.voice_combo.setMinimumWidth(200)
        self.voice_combo.addItem(T("client.voice_default"), "")
        self.voice_combo.setToolTip(T("client.voice_tip"))
        self.btn_voice = QPushButton(T("client.voice_refresh"))
        self.btn_voice.setIcon(self.style().standardIcon(QStyle.SP_BrowserReload))
        self.btn_voice.clicked.connect(self._fetch_voices)
        grid.addWidget(QLabel(T("client.voice")), 2, 0)
        grid.addWidget(self.voice_combo, 2, 1, 1, 3)
        grid.addWidget(self.btn_voice, 2, 4)

        # 对话模型 / 语音模型（直接切换服务端正在加载的模型，便于对比测试）
        self.llm_combo = QComboBox()
        self.llm_combo.setMinimumWidth(200)
        self.llm_combo.setToolTip(T("client.llm_model_tip"))
        self.llm_combo.currentIndexChanged.connect(self._on_llm_changed)
        self.btn_models = QPushButton(T("client.models_refresh"))
        self.btn_models.setIcon(self.style().standardIcon(QStyle.SP_BrowserReload))
        self.btn_models.setToolTip(T("client.models_refresh"))
        self.btn_models.clicked.connect(self._fetch_models)
        grid.addWidget(QLabel(T("client.llm_model")), 3, 0)
        grid.addWidget(self.llm_combo, 3, 1, 1, 3)
        grid.addWidget(self.btn_models, 3, 4)

        self.tts_combo = QComboBox()
        self.tts_combo.setMinimumWidth(200)
        self.tts_combo.setToolTip(T("client.tts_model_tip"))
        self.tts_combo.currentIndexChanged.connect(self._on_tts_changed)
        grid.addWidget(QLabel(T("client.tts_model")), 4, 0)
        grid.addWidget(self.tts_combo, 4, 1, 1, 4)

        grid.setColumnStretch(3, 1)
        grid.setColumnMinimumWidth(1, 180)
        outer.addWidget(card)

        # 对话区
        self.chat_view = QTextBrowser()
        self.chat_view.setOpenExternalLinks(False)
        self.chat_view.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        outer.addWidget(self.chat_view, 1)

        # 电平条 + 状态
        meter_row = QHBoxLayout()
        self.meter = QProgressBar()
        self.meter.setRange(0, 100)
        self.meter.setValue(0)
        self.meter.setTextVisible(False)
        self.status = QLabel(T("common.ready"))
        self.status.setObjectName("Status")
        meter_row.addWidget(self.meter, 1)
        meter_row.addWidget(self.status)
        outer.addLayout(meter_row)

        # 操作区
        self.btn_talk = QPushButton(T("client.talk"))
        self.btn_talk.setObjectName("Talk")
        self.btn_talk.pressed.connect(self._on_talk_press)
        self.btn_talk.released.connect(self._on_talk_release)
        self.btn_talk.setMinimumHeight(58)

        self.auto_play = QCheckBox(T("client.autoplay"))
        self.auto_play.setChecked(True)
        self.full_play = QCheckBox(T("client.fullplay"))
        self.full_play.setChecked(True)
        self.full_play.setToolTip(
            T("client.fullplay_tip")
        )
        self.btn_file = QPushButton(T("client.send_file"))
        self.btn_file.setIcon(self.style().standardIcon(QStyle.SP_DirOpenIcon))
        self.btn_file.clicked.connect(self._on_pick_file)
        self.btn_clear = QPushButton(T("client.clear_chat"))
        self.btn_clear.setIcon(self.style().standardIcon(QStyle.SP_DialogResetButton))
        self.btn_clear.clicked.connect(self._on_clear)

        side = QVBoxLayout()
        side.setSpacing(8)
        side.addWidget(self.auto_play)
        side.addWidget(self.full_play)
        side.addWidget(self.btn_file)
        side.addWidget(self.btn_clear)
        talk_row = QHBoxLayout()
        talk_row.addWidget(self.btn_talk, 3)
        talk_row.addLayout(side, 1)
        outer.addLayout(talk_row)

        # 文本输入
        text_row = QHBoxLayout()
        self.text_edit = QLineEdit()
        self.text_edit.setPlaceholderText(T("client.text_placeholder"))
        self.text_edit.returnPressed.connect(self._on_send_text)
        self.btn_send_text = QPushButton(T("client.send_text"))
        self.btn_send_text.setIcon(self.style().standardIcon(QStyle.SP_MediaPlay))
        self.btn_send_text.clicked.connect(self._on_send_text)
        text_row.addWidget(self.text_edit, 1)
        text_row.addWidget(self.btn_send_text)
        outer.addLayout(text_row)

        self.chat_view.setFont(QFont("Microsoft YaHei UI", 10))

    # ------------------------------------------------------------------ 工具
    def _update_port(self) -> None:
        self.port_spin.setValue(DEFAULT_PORTS[self.proto_combo.currentText()])

    def _selected_voice(self) -> str:
        data = self.voice_combo.currentData()
        return str(data) if data else ""

    def _fetch_voices(self) -> None:
        """从服务端拉取人声列表（不阻塞界面，失败就保持“服务器默认”）。"""
        if self._voices_busy:
            return
        self._voices_busy = True
        self.voices_worker = VoicesWorker(
            self.proto_combo.currentText().lower(),
            self.host_edit.text().strip(),
            self.port_spin.value(),
        )
        self.voices_worker.done.connect(self._fill_voices)
        self.voices_worker.failed.connect(self._on_voices_failed)
        self.voices_worker.finished.connect(self._on_voices_finished)
        self.voices_worker.start()

    def _fill_voices(self, payload: object) -> None:
        if not isinstance(payload, dict) or payload.get("status") == "error":
            return
        items = payload.get("voices") or []
        if not items:
            return
        keep = self._selected_voice()
        self.voice_combo.blockSignals(True)
        self.voice_combo.clear()
        self.voice_combo.addItem(T("client.voice_default"), "")
        for item in items:
            name = str(item.get("name") or item.get("id") or "")
            if item.get("default") and T("client.voice_default_mark").strip("（）()") not in name:
                name += T("client.voice_default_mark")
            self.voice_combo.addItem(name, str(item.get("id") or ""))
        idx = self.voice_combo.findData(keep)
        self.voice_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self.voice_combo.blockSignals(False)

    def _on_voices_failed(self, message: str) -> None:
        self._voices_busy = False

    def _on_voices_finished(self) -> None:
        self._voices_busy = False

    # ------------------------------------------------------------------ 模型下拉
    def _fetch_models(self) -> None:
        """从服务端拉取可用模型（对话模型 + 语音模型），失败时保持原列表。"""
        if self._models_busy or self._applying:
            return
        self._models_busy = True
        self.models_worker = ModelsWorker(
            self.proto_combo.currentText().lower(),
            self.host_edit.text().strip(),
            self.port_spin.value(),
        )
        self.models_worker.done.connect(self._fill_models)
        self.models_worker.failed.connect(self._on_models_failed)
        self.models_worker.start()

    def _on_models_failed(self, _message: str) -> None:
        self._models_busy = False

    def _fill_models(self, payload: object) -> None:
        self._models_busy = False
        if not isinstance(payload, dict) or payload.get("status") == "error":
            return
        self._llm_items = list(payload.get("llm") or [])
        self._tts_items = list(payload.get("tts") or [])
        self._fill_model_combo(self.llm_combo, self._llm_items)
        self._fill_model_combo(self.tts_combo, self._tts_items)
        self._fetch_voices()  # 语音模型变化会影响人声列表

    @staticmethod
    def _fill_model_combo(combo: QComboBox, items: list) -> None:
        """填充模型下拉：显示服务端清单，当前生效项设为选中，未下载项加后缀。"""
        active = next((str(i.get("id") or "") for i in items if i.get("active")), "")
        combo.blockSignals(True)
        combo.clear()
        for item in items:
            name = str(item.get("name") or item.get("id") or "")
            if not item.get("ready", True):
                name += T("client.model_not_ready_mark")
            combo.addItem(name, str(item.get("id") or ""))
        idx = combo.findData(active) if active else -1
        if idx >= 0:
            combo.setCurrentIndex(idx)
        combo.blockSignals(False)

    def _on_llm_changed(self, _index: int) -> None:
        self._request_model_apply("llm")

    def _on_tts_changed(self, _index: int) -> None:
        self._request_model_apply("tts")

    def _request_model_apply(self, kind: str) -> None:
        """把下拉选择同步到服务端（运行期重载模型）。"""
        if self._applying or self.busy:
            return
        items = self._llm_items if kind == "llm" else self._tts_items
        combo = self.llm_combo if kind == "llm" else self.tts_combo
        value = str(combo.currentData() or "")
        if not value:
            return
        item = next((i for i in items if str(i.get("id") or "") == value), None)
        name = str((item or {}).get("name") or value)
        if item is not None and not item.get("ready", True):
            QMessageBox.warning(self, T("common.hint"), T("client.model_not_ready", name=name))
            self._restore_active(kind)
            return
        if item is not None and item.get("active"):
            return  # 已经是服务端当前模型
        self._applying = True
        self.status.setText(T("client.model_switching", name=name))
        self.apply_worker = ApplyModelWorker(
            self.proto_combo.currentText().lower(),
            self.host_edit.text().strip(),
            self.port_spin.value(),
            kind, value, name,
        )
        self.apply_worker.done.connect(self._on_model_applied)
        self.apply_worker.failed.connect(self._on_model_apply_failed)
        self.apply_worker.start()

    def _restore_active(self, kind: str) -> None:
        """把下拉回退到服务端当前生效项（选择未下载/切换失败时用）。"""
        items = self._llm_items if kind == "llm" else self._tts_items
        combo = self.llm_combo if kind == "llm" else self.tts_combo
        active = next((str(i.get("id") or "") for i in items if i.get("active")), "")
        idx = combo.findData(active) if active else -1
        if idx >= 0:
            combo.blockSignals(True)
            combo.setCurrentIndex(idx)
            combo.blockSignals(False)

    def _on_model_applied(self, payload: object) -> None:
        self._applying = False
        if not isinstance(payload, dict):
            return
        self.status.setText(T("client.model_switched", name=str(payload.get("name") or "")))
        if payload.get("kind") == "tts":
            self._fetch_voices()  # 换引擎后人声清单会变
        self._fetch_models()

    def _on_model_apply_failed(self, message: str) -> None:
        self._applying = False
        self.status.setText(T("client.status_fail"))
        title, hint = self._friendly_error(message)
        QMessageBox.warning(self, title, hint)
        self._fetch_models()

    def _refresh_devices(self) -> None:
        self.device_combo.clear()
        try:
            devices = sd.query_devices()
            for idx, dev in enumerate(devices):
                if dev.get("max_input_channels", 0) > 0:
                    self.device_combo.addItem(f"{idx}: {dev['name'][:42]}", idx)
        except Exception as exc:
            self.device_combo.addItem(T("client.no_device_err", err=exc), None)
        if self.device_combo.count() == 0:
            self.device_combo.addItem(T("client.no_device"), None)

    def _device_index(self) -> int | None:
        return self.device_combo.currentData()

    def _set_busy(self, busy: bool, text: str = "") -> None:
        self.busy = busy
        for w in (self.btn_talk, self.btn_file, self.btn_send_text, self.btn_test, self.text_edit,
                  self.voice_combo, self.llm_combo, self.tts_combo, self.btn_models, self.btn_voice):
            w.setEnabled(not busy)
        if busy:
            self.status.setText(text or T("client.processing"))
        self.status_dot.setText(T("client.status_busy") if busy else T("client.status_ready"))
        self.status_dot.setStyleSheet(self._dot_style("busy" if busy else "ok"))

    @staticmethod
    def _dot_style(color_key: str) -> str:
        """连接状态圆点的配色：取当前色板（offline / busy / ok / err）。"""
        return f"color:{PAL[color_key]}; font-size:13px;"

    def _append_user(self, text: str) -> None:
        self.chat_view.append(
            f'<div style="margin:8px 0; text-align:right;">'
            f'<span style="background:{PAL["bubble_user_bg"]}; color:{PAL["bubble_user_fg"]}; padding:8px 12px;'
            f' border-radius:10px; display:inline-block; max-width:80%;">{self._esc(text)}</span></div>'
        )
        self.chat_view.verticalScrollBar().setValue(self.chat_view.verticalScrollBar().maximum())

    def _append_bot(self, text: str, meta: str = "") -> None:
        extra = (f'<div style="color:{PAL["meta_fg"]}; font-size:11px; margin-top:4px;">'
                 f'{self._esc(meta)}</div>') if meta else ""
        self.chat_view.append(
            f'<div style="margin:8px 0; text-align:left;">'
            f'<span style="background:{PAL["bubble_bot_bg"]}; color:{PAL["bubble_bot_fg"]}; padding:8px 12px;'
            f' border:1px solid {PAL["bubble_bot_border"]};'
            f' border-radius:10px; display:inline-block; max-width:80%;">{self._esc(text)}</span>{extra}</div>'
        )
        self.chat_view.verticalScrollBar().setValue(self.chat_view.verticalScrollBar().maximum())

    def _append_bot_stream(self, text: str, first: bool) -> None:
        """逐句模式：每句单独一段气泡，首句带上边距，看起来是一条回复在增长。"""
        top = "8px" if first else "2px"
        self.chat_view.append(
            f'<div style="margin:{top} 0 2px 0; text-align:left;">'
            f'<span style="background:{PAL["bubble_bot_bg"]}; color:{PAL["bubble_bot_fg"]}; padding:8px 12px;'
            f' border:1px solid {PAL["bubble_bot_border"]};'
            f' border-radius:10px; display:inline-block; max-width:80%;">{self._esc(text)}</span></div>'
        )
        self.chat_view.verticalScrollBar().setValue(self.chat_view.verticalScrollBar().maximum())

    def _append_meta(self, meta: str) -> None:
        if meta:
            self.chat_view.append(
                f'<div style="color:{PAL["meta_fg"]}; font-size:11px; margin:0 0 8px 2px;">'
                f'{self._esc(meta)}</div>'
            )

    def _append_system(self, text: str) -> None:
        self.chat_view.append(
            f'<div style="color:{PAL["meta_fg"]}; font-size:12px; text-align:center; margin:6px 0;">'
            f'{self._esc(text)}</div>'
        )

    @staticmethod
    def _esc(text: str) -> str:
        return (text or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    def _update_level(self) -> None:
        if self.recorder._stream is not None:
            self.meter.setValue(min(100, int(self.recorder.level * 320)))
        elif self.meter.value() > 0:
            self.meter.setValue(0)

    # ------------------------------------------------------------------ 动作
    def _on_talk_press(self) -> None:
        if self.busy:
            return
        try:
            self.recorder.start(self._device_index())
        except Exception as exc:
            QMessageBox.warning(self, T("client.mic_unavailable"), T("client.mic_error", err=exc))
            return
        self.btn_talk.setText(T("client.talk_release"))
        self.btn_talk.setProperty("recording", "true")
        self.btn_talk.style().unpolish(self.btn_talk)
        self.btn_talk.style().polish(self.btn_talk)
        self.status.setText(T("client.recording"))

    def _on_talk_release(self) -> None:
        if self.recorder._stream is None:
            return
        audio = self.recorder.stop()
        self.btn_talk.setText(T("client.talk"))
        self.btn_talk.setProperty("recording", "false")
        self.btn_talk.style().unpolish(self.btn_talk)
        self.btn_talk.style().polish(self.btn_talk)
        seconds = len(audio) / 2 / SAMPLE_RATE
        if seconds < 0.3:
            self.status.setText(T("client.record_short"))
            return
        self.status.setText(T("client.recorded", seconds=f"{seconds:.1f}"))
        self._send_audio(audio)

    def _on_pick_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, T("client.choose_audio"), "", T("client.audio_filter")
        )
        if not path:
            return
        try:
            data = Path(path).read_bytes()
            if data[:4] != b"RIFF":  # 非 WAV 时转成 16k WAV 再发送
                audio, sr = sf.read(io.BytesIO(data), dtype="int16", always_2d=True)
                mono = audio.mean(axis=1).astype(np.int16)
                buf = io.BytesIO()
                sf.write(buf, mono, sr, format="WAV", subtype="PCM_16")
                data = buf.getvalue()
        except Exception as exc:
            QMessageBox.warning(self, T("client.read_failed"), str(exc))
            return
        self._append_system(T("client.sending_file", name=Path(path).name))
        self._send_audio(data)

    def _on_send_text(self) -> None:
        text = self.text_edit.text().strip()
        if not text or self.busy:
            return
        self.text_edit.clear()
        self._append_user(text)
        self._send(text=text)

    def _on_test(self) -> None:
        if self.busy:
            return
        self._set_busy(True, T("client.status_testing"))
        self.worker = Worker(self.proto_combo.currentText().lower(), self.host_edit.text().strip(),
                            self.port_spin.value(), self.session_id, ping=True)
        self.worker.done.connect(self._on_test_ok)
        self.worker.failed.connect(self._on_failed)
        self.worker.start()

    def _on_test_ok(self, info: object) -> None:
        self._set_busy(False)
        detail = ""
        if isinstance(info, dict):
            body = info.get("info") or info
            try:
                llm = body["llm"]
                detail = T("client.conn_detail", model=llm["model"], gpu=llm["gpu_offload"], stt=body["stt"]["device"])
            except Exception:
                detail = ""
        self.status_dot.setText(T("client.status_connected"))
        self.status_dot.setStyleSheet(self._dot_style("ok"))
        self.status.setText(T("client.conn_ok") + detail)
        self._fetch_voices()
        self._fetch_models()

    def _send_audio(self, audio: bytes) -> None:
        if self.busy:
            return
        self._append_system(T("client.sending_voice", seconds=f"{len(audio)/2/SAMPLE_RATE:.1f}"))
        self._send(audio=audio)

    def _send(self, audio: bytes = b"", text: str = "") -> None:
        self._set_busy(True, T("client.status_recognizing"))
        self._expect_transcript = bool(audio)
        self._stream_audio = self.auto_play.isChecked()
        self._full_play = self._stream_audio and self.full_play.isChecked()
        self._req_t0 = time.time()
        self._first_audio_at = 0.0
        self._bot_streamed = False
        self.player.stop()
        self.worker = Worker(self.proto_combo.currentText().lower(), self.host_edit.text().strip(),
                            self.port_spin.value(), self.session_id, audio=audio, text=text,
                            voice=self._selected_voice())
        self.worker.transcript.connect(self._on_transcript)
        self.worker.reply_text.connect(self._on_reply_text)
        self.worker.audio_chunk.connect(self._on_audio)
        self.worker.sentence.connect(self._on_sentence)
        self.worker.done.connect(self._on_reply)
        self.worker.failed.connect(self._on_failed)
        self.worker.start()

    # ------------------------------------------------------------------ 流式回调
    def _on_transcript(self, text: str) -> None:
        if text and self._expect_transcript:
            self._append_user(text)
        self._expect_transcript = False
        self.status.setText(T("client.recognized"))

    def _on_reply_text(self, text: str) -> None:
        self.status.setText(T("client.reply_ready"))

    def _on_sentence(self, text: str, index: int, total: int) -> None:
        """逐句同步：服务端每发一句文字+语音，界面就上屏这一句。"""
        if not text:
            return
        self._bot_streamed = True
        self._append_bot_stream(text, first=(index == 0))
        if total:
            self.status.setText(T("client.playing", index=index + 1, total=total))

    def _on_audio(self, pcm: bytes, sample_rate: int) -> None:
        if not self._stream_audio or self._full_play:
            return
        if not self._first_audio_at and self._req_t0:
            self._first_audio_at = time.time() - self._req_t0
        self.player.feed(pcm, sample_rate)

    def _play_wav_bytes(self, wav: bytes) -> None:
        """整段播放：把服务端合成的完整 WAV 一次性交给播放器。"""
        try:
            with wave.open(io.BytesIO(wav), "rb") as wf:
                sr = wf.getframerate()
                pcm = wf.readframes(wf.getnframes())
        except Exception:
            return
        self.player.stop()
        self.player.feed(pcm, sr)
        self.player.finish()

    def _on_reply(self, reply: object) -> None:
        assert isinstance(reply, ChatReply)
        self._set_busy(False)
        self._expect_transcript = False
        if self._stream_audio and self._full_play and reply.wav:
            self._play_wav_bytes(reply.wav)
        else:
            self.player.finish()
        if not reply.reply:
            self._append_bot(T("client.no_speech_reply"))
            self.status.setText(T("client.no_speech"))
            self.player.stop()
            return
        timings = reply.timings or {}
        meta = " · ".join(
            f"{k.upper()} {v}s" for k, v in timings.items() if isinstance(v, (int, float))
        )
        if self._first_audio_at:
            meta = (meta + " · " + T("client.meta_first_audio", seconds=f"{self._first_audio_at:.2f}")).strip(" ·")
        if reply.elapsed:
            meta = (meta + " · " + T("client.meta_elapsed", seconds=f"{reply.elapsed:.2f}")).strip(" ·")
        hits = getattr(reply, "keywords", None) or []
        if hits:
            labels = ", ".join(dict.fromkeys(
                str(h.get("id") or h.get("action")) for h in hits if isinstance(h, dict)))
            if labels:
                meta = (meta + " · " + T("client.keywords") + ": " + labels).strip(" ·")
        if self._bot_streamed:
            self._append_meta(meta)
        else:
            self._append_bot(reply.reply, meta)
        self.status.setText(T("common.done") + (f" ({meta})" if meta else ""))

    def _change_lang(self, _index: int) -> None:
        """切换界面语言。

        不重启进程：单文件 exe 由 PyInstaller 解包到临时目录，重新拉起自身容易出现
        解包目录被清理导致的启动崩溃。这里直接把主窗口重建一遍，加载新语言词条。
        """
        code = self.lang_combo.currentData()
        if not code or code == current_lang():
            return
        if self.busy:
            QMessageBox.information(self, T("common.hint"), T("client.busy_lang"))
            idx = self.lang_combo.findData(current_lang())
            if idx >= 0:
                self.lang_combo.blockSignals(True)
                self.lang_combo.setCurrentIndex(idx)
                self.lang_combo.blockSignals(False)
            return
        save_lang(code)
        set_lang(code)
        QTimer.singleShot(0, self._rebuild_ui)

    def _change_theme(self, _index: int) -> None:
        """切换明暗皮肤：保存偏好 -> 换全局样式 -> 原地重建窗口刷新内联颜色。

        与语言切换不同，这里不限制“忙碌中”，随时都能换皮肤。
        """
        theme = self.theme_combo.currentData()
        if not theme or theme == THEME:
            return
        save_theme("client", theme)
        apply_theme(theme)
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(build_qss(theme))
        QTimer.singleShot(0, self._rebuild_ui)

    def _rebuild_ui(self) -> None:
        """用新语言重建窗口：新窗口先显示，再关闭旧窗口与托盘图标。"""
        new = MainWindow()
        new.resize(self.size())
        new.move(self.pos())
        new.show()
        new.raise_()
        try:
            self.player.stop()
        except Exception:
            pass
        try:
            self.tray.hide()
        except Exception:
            pass
        self.close()
        self.deleteLater()

    def _show_help(self) -> None:
        HelpDialog(self).exec_()

    def _show_tts(self) -> None:
        voices = [(self.voice_combo.itemData(i), self.voice_combo.itemText(i))
                  for i in range(self.voice_combo.count())]
        dialog = TtsDialog(
            self.proto_combo.currentText().lower(),
            self.host_edit.text().strip(),
            self.port_spin.value(),
            self,
            voices=voices,
            current=self._selected_voice(),
        )
        dialog.exec_()

    def _friendly_error(self, message: str) -> tuple[str, str]:
        """把网络异常翻译成可操作的提示（文案跟随界面语言）。"""
        low = message.lower()
        if "10061" in message or "refused" in low or "积极拒绝" in message:
            return T("client.err_refused_title"), T("client.err_refused")
        if "10060" in message or "timed out" in low or "timeout" in low:
            return T("client.err_timeout_title"), T("client.err_timeout")
        if "udp" in low and ("empty" in low or "无响应" in message):
            return T("client.err_udp_title"), T("client.err_udp")
        return T("client.err_fail_title"), message

    def _on_failed(self, message: str) -> None:
        self._set_busy(False)
        self.player.stop()
        self.status_dot.setText(T("client.status_unconnected"))
        self.status_dot.setStyleSheet(self._dot_style("err"))
        self.status.setText(T("client.status_fail"))
        title, hint = self._friendly_error(message)
        self._append_system(f"{title}：{hint.splitlines()[0]}")
        QMessageBox.warning(self, title, hint)

    def _on_clear(self) -> None:
        self.chat_view.clear()
        self.session_id = f"gui-{uuid.uuid4().hex[:8]}"
        self._append_system(T("client.session_reset", sid=self.session_id))
        self.status.setText(T("common.ready"))

    def closeEvent(self, event) -> None:  # noqa: N802
        if self.recorder._stream is not None:
            self.recorder.stop()
        self.player.stop()
        if self.worker is not None and self.worker.isRunning():
            # 关掉底层连接让阻塞中的接收立即返回，否则要白等到超时
            transport = self.worker.transport
            if transport is not None and hasattr(transport, "close"):
                try:
                    transport.close()
                except Exception:
                    pass
            self.worker.wait(1500)
        for thread in (self.voices_worker, self.models_worker, self.apply_worker):
            if thread is not None and thread.isRunning():  # 等后台请求收尾，避免 QThread 被销毁
                thread.wait(5000)
        self.tray.hide()  # 退出时移除托盘图标
        event.accept()


def main() -> None:
    app = QApplication(sys.argv)
    app.setApplicationName("EchoLearn 回声学堂")
    app.setOrganizationName("EchoLearn")
    app.setWindowIcon(QIcon(str(ICON_ICO)))  # 窗口/任务栏图标
    if sys.platform == "win32":  # 让任务栏使用应用自身图标而非 python 图标
        try:
            import ctypes

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("EchoLearn.VoiceClient")
        except Exception:
            pass
    app.setStyleSheet(build_qss())
    win = MainWindow()
    win.show()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()